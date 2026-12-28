from dataclasses import dataclass, field
from uuid import UUID, uuid5

from app.integrations.sdwan_csp_api.gateways.enums import SdwanDeviceObjectType
from app.modules.canonical.nat.application.dto import CanonicalNatRuleDetailDTO
from app.modules.canonical.nat.domain.enums import (
    NatAction,
    NatEgressMode,
    NatOperandOperator,
    NatOperandRole,
    NatTranslationSide,
)
from app.modules.mapping.domain.entities import MappingScope
from app.modules.mapping.domain.enums import MappingScopeRulesPriority
from app.modules.mapping.ports.canonical_reader.schemas import CanonicalScopeEntities

INTERFACE_ZONE_ROLES = (
    NatOperandRole.INGRESS_INTERFACE,
    NatOperandRole.ROUTED_EGRESS_INTERFACE,
)


@dataclass(frozen=True, slots=True)
class NatInterfaceZoneTarget:
    id: UUID
    role: NatOperandRole
    interface_id: UUID | None
    interface_name: str
    is_any: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class NatMappingScope(MappingScope):
    sdwan_target_name: str
    source_rules: tuple[CanonicalNatRuleDetailDTO, ...]
    entities: CanonicalScopeEntities
    rule_service_ids: dict[UUID, tuple[UUID, ...]]
    interface_zone_hints: dict[UUID, str]
    reverse_origin_ids: set[UUID]
    any_address_id: UUID | None
    interface_zones: dict[UUID, tuple[int, ...]] = field(default_factory=dict)
    sdwan_target_type: SdwanDeviceObjectType | None = None
    is_cluster: bool = False
    snat_pat_ports: dict[UUID, tuple[int, int] | None] = field(default_factory=dict)

    @property
    def target_type(self) -> SdwanDeviceObjectType:
        if self.sdwan_target_type is not None:
            return self.sdwan_target_type
        if self.rules_priority == MappingScopeRulesPriority.LOCAL:
            return SdwanDeviceObjectType.DEVICE
        return SdwanDeviceObjectType.GROUP

    @property
    def canonical_nat_rule_ids(self) -> tuple[UUID, ...]:
        return tuple(detail.rule.id for detail in self.source_rules)


def is_dnat_only(detail: CanonicalNatRuleDetailDTO) -> bool:
    if detail.translations:
        return all(
            row.side == NatTranslationSide.DESTINATION for row in detail.translations
        )
    return (
        detail.rule.action == NatAction.NO_TRANSLATION
        and detail.rule.match_side == NatTranslationSide.DESTINATION
    )


def interface_zone_targets(
    detail: CanonicalNatRuleDetailDTO,
) -> list[NatInterfaceZoneTarget]:
    dnat_only = is_dnat_only(detail)
    targets = [
        NatInterfaceZoneTarget(
            row.id,
            row.role,
            row.target_interface_id,
            row.target_interface.name if row.target_interface else "Unknown interface",
        )
        for row in detail.operands
        if row.role in INTERFACE_ZONE_ROLES
        and row.operator == NatOperandOperator.IN
        and (not dnat_only or row.role == NatOperandRole.INGRESS_INTERFACE)
    ]
    rule = detail.rule
    if (
        not dnat_only
        and rule.egress_mode == NatEgressMode.OVERRIDE
        and rule.egress_override_interface_id is not None
        and all(
            row.role
            not in (
                NatOperandRole.ROUTED_EGRESS_INTERFACE,
                NatOperandRole.ROUTED_EGRESS_ZONE,
            )
            for row in detail.operands
        )
    ):
        interface = detail.egress_override_interface
        # Overrides belong to the Canonical rule and have no match operand ID.
        targets.append(
            NatInterfaceZoneTarget(
                rule.id,
                NatOperandRole.ROUTED_EGRESS_INTERFACE,
                rule.egress_override_interface_id,
                interface.name if interface else "Unknown interface",
            )
        )
    # Any has no operand in Canonical. Keep independent assignment keys for both sides.
    roles = {row.role for row in detail.operands}
    for role, zone_role in (
        (NatOperandRole.INGRESS_INTERFACE, NatOperandRole.INGRESS_ZONE),
        (NatOperandRole.ROUTED_EGRESS_INTERFACE, NatOperandRole.ROUTED_EGRESS_ZONE),
    ):
        if role == NatOperandRole.ROUTED_EGRESS_INTERFACE and (
            dnat_only or rule.egress_mode == NatEgressMode.OVERRIDE
        ):
            continue
        if role not in roles and zone_role not in roles:
            targets.append(
                NatInterfaceZoneTarget(
                    uuid5(rule.id, role.value), role, None, "Any", is_any=True
                )
            )
    return targets
