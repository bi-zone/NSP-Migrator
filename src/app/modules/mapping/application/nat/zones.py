from dataclasses import dataclass
from uuid import UUID

from app.modules.canonical.nat.application.dto import CanonicalNatRuleDetailDTO
from app.modules.canonical.nat.domain.enums import NatOperandRole
from app.modules.mapping.application.nat.policy import (
    INTERFACE_ZONE_ROLE,
    INTERFACE_ZONE_TYPES,
    interface_snat_mode,
)
from app.modules.mapping.domain.exceptions import (
    MappingModuleDomainValidationError,
    MappingModuleNotFoundError,
)
from app.modules.mapping.domain.nat_scope import (
    INTERFACE_ZONE_ROLES,
    NatMappingScope,
    interface_zone_targets,
)
from app.modules.mapping.ports.gateways import MappingSDWANGatewayProviderPort
from app.modules.mapping.ports.nat_scope import NatMappingScopeRepositoryPort


@dataclass(frozen=True, slots=True)
class AssignNatInterfaceZonesCommand:
    scope_id: UUID
    direction: NatOperandRole
    zone_ids: tuple[int, ...]
    operand_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class AssignNatRuleZonesCommand:
    scope_id: UUID
    rule_id: UUID
    assignments: dict[UUID, tuple[int, ...]]


class AssignNatInterfaceZonesUseCase:
    def __init__(
        self,
        repository: NatMappingScopeRepositoryPort,
        gateway_provider: MappingSDWANGatewayProviderPort,
    ) -> None:
        self.repository = repository
        self.gateway_provider = gateway_provider

    async def assign_unresolved_any(self, scope: NatMappingScope) -> int:
        """Snapshot the available zones only for currently unmapped Any sides."""
        pending = {
            target.id
            for detail in scope.source_rules
            for target in interface_zone_targets(detail)
            if target.is_any and not scope.interface_zones.get(target.id)
        }
        if not pending:
            return 0
        async with self.gateway_provider.acquire(
            scope.csp_profile_id, scope.vpc_id, scope_created_at=scope.created_at
        ) as gateway:
            gateway.require_nat_support()
            zones = await gateway.get_zones()
        zone_ids = tuple(sorted({zone.id for zone in zones}))
        if not zone_ids:
            raise MappingModuleDomainValidationError(
                "Для Any не найдены зоны в каталоге CSP."
            )
        # Keep manual selections made while the catalog was loading.
        current = await self.repository.get_scope_by_id(scope.id)
        if current is None:
            raise MappingModuleNotFoundError("Область сопоставления NAT не найдена.")
        assignments = {
            key: zone_ids for key in pending if not current.interface_zones.get(key)
        }
        if assignments:
            await self.repository.assign_interface_zones(scope.id, assignments)
        return len(assignments)

    async def execute(
        self, command: AssignNatInterfaceZonesCommand | AssignNatRuleZonesCommand
    ) -> None:
        scope = await self.repository.get_scope_by_id(command.scope_id)
        if scope is None:
            raise MappingModuleNotFoundError("NAT mapping scope not found")

        assignments = (
            _rule_assignments(command, scope.source_rules)
            if isinstance(command, AssignNatRuleZonesCommand)
            else _direction_assignments(command, scope.source_rules)
        )
        assignments = {
            target_id: tuple(sorted(set(zone_ids)))
            for target_id, zone_ids in assignments.items()
        }
        selected = {
            zone_id for zone_ids in assignments.values() for zone_id in zone_ids
        }
        if selected:
            async with self.gateway_provider.acquire(
                scope.csp_profile_id, scope.vpc_id, scope_created_at=scope.created_at
            ) as gateway:
                gateway.require_nat_support()
                zones = await gateway.get_zones()
            if not selected <= {zone.id for zone in zones}:
                raise MappingModuleDomainValidationError(
                    "Selected zones are unavailable in the scope's CSP catalog"
                )
            non_interface_zones = {
                zone.id for zone in zones if zone.type not in INTERFACE_ZONE_TYPES
            }
            for detail in scope.source_rules:
                for row in detail.translations:
                    mode = interface_snat_mode(detail, row)
                    if mode is None:
                        continue
                    if any(
                        target.role == INTERFACE_ZONE_ROLE[mode]
                        and non_interface_zones.intersection(
                            assignments.get(target.id, ())
                        )
                        for target in interface_zone_targets(detail)
                    ):
                        label = "Source" if mode == "in_iface" else "Destination"
                        raise MappingModuleDomainValidationError(
                            f"{detail.rule.name}: {label} zones must be LAN or WAN "
                            "for interface SNAT"
                        )
        await self.repository.assign_interface_zones(scope.id, assignments)


def _direction_assignments(
    command: AssignNatInterfaceZonesCommand,
    rules: tuple[CanonicalNatRuleDetailDTO, ...],
) -> dict[UUID, tuple[int, ...]]:
    if command.direction not in INTERFACE_ZONE_ROLES:
        raise MappingModuleDomainValidationError("Select source or destination")

    target_ids = [
        target.id
        for detail in rules
        for target in interface_zone_targets(detail)
        if not target.is_any
        and target.role == command.direction
        and (command.operand_id is None or target.id == command.operand_id)
    ]
    if not target_ids:
        raise MappingModuleDomainValidationError(
            "No matching interfaces in the NAT scope"
        )
    return dict.fromkeys(target_ids, command.zone_ids)


def _rule_assignments(
    command: AssignNatRuleZonesCommand,
    rules: tuple[CanonicalNatRuleDetailDTO, ...],
) -> dict[UUID, tuple[int, ...]]:
    rule = next((detail for detail in rules if detail.rule.id == command.rule_id), None)
    if rule is None:
        raise MappingModuleNotFoundError("NAT rule not found in the mapping scope")
    target_ids = {target.id for target in interface_zone_targets(rule)}
    if not command.assignments or not command.assignments.keys() <= target_ids:
        raise MappingModuleDomainValidationError(
            "Zones can only be set for this rule's interfaces"
        )
    return command.assignments
