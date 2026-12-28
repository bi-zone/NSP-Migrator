from dataclasses import dataclass
from uuid import NAMESPACE_OID, UUID, uuid4, uuid5

from app.integrations.sdwan_csp_api.gateways.enums import SdwanDeviceObjectType
from app.modules.canonical.nat.domain.enums import NatOperandRole
from app.modules.common.domain.utils import get_utc_now
from app.modules.mapping.application.nat.policy import validate_nat_placement
from app.modules.mapping.domain.enums import MappingScopeRulesPriority
from app.modules.mapping.domain.exceptions import (
    MappingModuleDomainValidationError,
    MappingModuleNotFoundError,
)
from app.modules.mapping.domain.nat_scope import NatMappingScope
from app.modules.mapping.ports.canonical_reader.schemas import (
    CanonicalAddrObject,
    CanonicalAddrObjKind,
    CanonicalScopeEntities,
)
from app.modules.mapping.ports.gateways import MappingSDWANGatewayProviderPort
from app.modules.mapping.ports.nat_scope import (
    CanonicalNatSelectionReader,
    NatMappingScopeRepositoryPort,
)
from app.modules.mapping.services.mapping_objects.mapping_objects_service import (
    MappingObjectsService,
)
from app.modules.mapping.services.mapping_rules.nat_services import collect_nat_services


@dataclass(frozen=True, slots=True)
class CreateNatMappingScopeCommand:
    mapping_scope_title: str
    canonical_snapshot_id: UUID
    canonical_nat_rule_ids: tuple[UUID, ...]
    csp_profile_id: UUID
    vpc_id: str
    sdwan_target_id: str
    rules_priority: MappingScopeRulesPriority = MappingScopeRulesPriority.LOCAL


@dataclass(frozen=True, slots=True)
class CreateNatMappingScopeResult:
    nat_mapping_scope_id: UUID


class CreateNatMappingScopeUseCase:
    def __init__(
        self,
        canonical_reader: CanonicalNatSelectionReader,
        sdwan_gateway_provider: MappingSDWANGatewayProviderPort,
        repository: NatMappingScopeRepositoryPort,
    ) -> None:
        self._canonical_reader = canonical_reader
        self._sdwan_gateway_provider = sdwan_gateway_provider
        self._repository = repository

    async def execute(
        self, command: CreateNatMappingScopeCommand
    ) -> CreateNatMappingScopeResult:
        title = command.mapping_scope_title.strip()
        if (
            not title
            or not command.vpc_id.strip()
            or not command.sdwan_target_id.strip()
        ):
            raise MappingModuleDomainValidationError(
                "Migration name, VPC and Install On target are required"
            )
        if command.rules_priority not in (
            MappingScopeRulesPriority.LOCAL,
            MappingScopeRulesPriority.PRE,
            MappingScopeRulesPriority.POST,
        ):
            raise MappingModuleDomainValidationError(
                "NAT placement must be LOCAL, PRE or POST"
            )

        requested_ids = tuple(dict.fromkeys(command.canonical_nat_rule_ids))
        if not requested_ids:
            raise MappingModuleDomainValidationError("Select at least one NAT rule")
        selection = await self._canonical_reader.execute(
            command.canonical_snapshot_id, requested_ids
        )
        if {detail.rule.id for detail in selection.rules} != set(requested_ids):
            raise MappingModuleDomainValidationError(
                "All selected NAT rules must belong to the canonical snapshot"
            )

        allowed_vpcs = await self._sdwan_gateway_provider.discover_vpcs(
            command.csp_profile_id
        )
        if not any(vpc.vpc_id == command.vpc_id for vpc in allowed_vpcs):
            raise MappingModuleNotFoundError(f"VPC {command.vpc_id} is unavailable")

        async with self._sdwan_gateway_provider.acquire(
            command.csp_profile_id, command.vpc_id
        ) as gateway:
            gateway.require_nat_support()
            target = await gateway.get_device_object(dev_obj_id=command.sdwan_target_id)
            if (
                target is None
                or target.dev_obj_id != command.sdwan_target_id
                or target.type
                not in (SdwanDeviceObjectType.DEVICE, SdwanDeviceObjectType.GROUP)
            ):
                raise MappingModuleNotFoundError(
                    f"Install On target {command.sdwan_target_id} is unavailable"
                )
            priority = command.rules_priority
            validate_nat_placement(target.type, priority, is_cluster=target.is_cluster)
            catalog = await gateway.get_sdwan_full_catalog()

        services, rule_service_ids = collect_nat_services(selection.rules)
        addresses = list(selection.entities.addr_objects)
        any_address_id: UUID | None = None
        if any(
            not both_address_sides_present({row.role for row in detail.operands})
            for detail in selection.rules
        ):
            any_address = next(
                (obj for obj in addresses if obj.kind == CanonicalAddrObjKind.ANY_ADDR),
                None,
            )
            if any_address is None:
                any_address = CanonicalAddrObject(
                    id=uuid5(NAMESPACE_OID, "nat-address/any"),
                    kind=CanonicalAddrObjKind.ANY_ADDR,
                    name="Any address",
                )
                addresses.append(any_address)
            any_address_id = any_address.id
        entities = CanonicalScopeEntities(
            zones=selection.entities.zones,
            addr_objects=addresses,
            services=selection.entities.services + services,
        )
        scope = NatMappingScope(
            id=uuid4(),
            title=title,
            canonical_snapshot_id=command.canonical_snapshot_id,
            csp_profile_id=command.csp_profile_id,
            vpc_id=command.vpc_id,
            sdwan_target_id=target.dev_obj_id,
            sdwan_target_name=target.name,
            sdwan_target_type=target.type,
            is_cluster=target.is_cluster,
            rules_priority=priority,
            catalog_fingerprint=catalog.get_fingerprint(),
            created_at=get_utc_now(),
            source_rules=selection.rules,
            entities=entities,
            rule_service_ids=rule_service_ids,
            interface_zone_hints=selection.interface_zone_hints,
            reverse_origin_ids=selection.reverse_origin_ids,
            any_address_id=any_address_id,
        )
        results = MappingObjectsService.build_results(
            mapping_scope_id=scope.id,
            canonical_scope_entities=entities,
            sdwan_full_catalog=catalog,
        )
        await self._repository.add_nat_scope(scope, results)
        return CreateNatMappingScopeResult(nat_mapping_scope_id=scope.id)


class GetNatMappingScopeUseCase:
    def __init__(self, repository: NatMappingScopeRepositoryPort) -> None:
        self._repository = repository

    async def execute(self, scope_id: UUID) -> NatMappingScope | None:
        return await self._repository.get_scope_by_id(scope_id)

    async def list_recent(self) -> list[NatMappingScope]:
        return await self._repository.list_recent_nat_scopes()


def both_address_sides_present(roles: set[NatOperandRole]) -> bool:
    return bool(
        roles & {NatOperandRole.SRC_OBJECT, NatOperandRole.SRC_INTERFACE_ADDRESS}
        and roles & {NatOperandRole.DST_OBJECT, NatOperandRole.DST_INTERFACE_ADDRESS}
    )
