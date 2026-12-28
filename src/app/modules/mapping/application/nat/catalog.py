from uuid import UUID

from app.integrations.sdwan_csp_api.gateways.enums import SdwanAddrObjectType
from app.integrations.sdwan_csp_api.gateways.models import SdwanFullCatalog
from app.modules.mapping.application.nat.models import (
    NatAddressRef,
    NatOperandMapping,
    NatRuleProjection,
)
from app.modules.mapping.domain.entities import MappingEntityResult
from app.modules.mapping.domain.enums import CandidateMatchStrategy, MappingEntityType
from app.modules.mapping.domain.exceptions import (
    MappingModuleDomainValidationError,
    MappingModuleNotFoundError,
)
from app.modules.mapping.domain.nat_scope import NatMappingScope
from app.modules.mapping.services.mapping_rules.canonical_addr_objs_index import (
    CanonicalAddrObjectIndex,
)
from app.modules.mapping.services.mapping_rules.canonical_services_index import (
    CanonicalServiceIndex,
)
from app.modules.mapping.services.mapping_rules.sdwan_full_catalog_index import (
    SdwanFullCatalogIndex,
)

_FIELD_REQUIREMENTS = {
    "src_zone": "FR.NAT.02.15",
    "dst_zone": "FR.NAT.02.16",
    "src_address": "FR.NAT.02.17",
    "dst_address": "FR.NAT.02.18",
    "service": "FR.NAT.02.20",
    "snat": "FR.NAT.02.28",
    "dnat": "FR.NAT.02.34",
}


class NatCatalogResolution:
    def __init__(
        self,
        scope: NatMappingScope,
        results: list[MappingEntityResult],
        catalog: SdwanFullCatalog,
    ) -> None:
        self.scope = scope
        self.results = {
            (result.entity_type, result.canonical_entity_id): result
            for result in results
        }
        self.addresses = {item.id: item for item in catalog.addr_objs}
        self.zones = {item.id: item for item in catalog.zones}
        self.services = {item.id: item for item in catalog.services}
        self.catalog_index = SdwanFullCatalogIndex(catalog)
        self.addr_index = CanonicalAddrObjectIndex(scope.entities.addr_objects)
        self.service_index = CanonicalServiceIndex(scope.entities.services)

    def mapping_result(
        self, entity_type: MappingEntityType, entity_id: UUID
    ) -> MappingEntityResult | None:
        return self.results.get((entity_type, entity_id))

    def resolve_addresses(
        self,
        draft: NatRuleProjection,
        role: str,
        entity_id: UUID,
        field: str,
        address_types: frozenset[SdwanAddrObjectType],
    ) -> list[NatAddressRef]:
        try:
            entity = self.addr_index.get(entity_id)
            group_name = entity.name if self.addr_index.is_group(entity_id) else None
            leaves = (
                self.addr_index.resolve_group_leaves(entity_id)
                if group_name is not None
                else (entity,)
            )
        except (
            MappingModuleDomainValidationError,
            MappingModuleNotFoundError,
        ):
            draft.limitations.append(f"Мигратор не смог раскрыть адресный объект «{role}» ({entity_id}). Проверьте состав группы и ссылки.")
            return []
        if not leaves:
            draft.limitations.append(f"В адресной группе «{entity.name}» нет объектов ({role}).")
        refs = []
        for leaf in leaves:
            selected_id = self.resolve_entity(
                draft,
                role,
                MappingEntityType.ADDR,
                leaf.id,
                leaf.name,
                canonical_group_name=group_name,
                field=field,
                address_types=address_types,
                canonical_value=leaf.cidr
                or (
                    f"{leaf.range_start}–{leaf.range_end}" if leaf.range_start else None
                )
                or leaf.fqdn,
            )
            if selected_id is not None:
                refs.append(self._address_ref(selected_id))
        return refs

    def resolve_services(
        self, draft: NatRuleProjection, entity_id: UUID
    ) -> list[int]:
        try:
            entity = self.service_index.get(entity_id)
            leaves = (
                self.service_index.resolve_group_leaves(entity_id)
                if self.service_index.is_group(entity_id)
                else (entity,)
            )
        except (
            MappingModuleDomainValidationError,
            MappingModuleNotFoundError,
        ):
            draft.limitations.append(f"Мигратор не смог раскрыть сервис ({entity_id}). Проверьте состав группы и ссылки.")
            return []
        if not leaves:
            draft.limitations.append(f"В группе сервисов «{entity.name}» нет объектов.")
        return [
            selected
            for leaf in leaves
            if (
                selected := self.resolve_entity(
                    draft,
                    "Service",
                    MappingEntityType.SERVICE,
                    leaf.id,
                    leaf.name,
                    field="service",
                )
            )
            is not None
        ]

    def resolve_entity(
        self,
        draft: NatRuleProjection,
        role: str,
        entity_type: MappingEntityType,
        entity_id: UUID,
        name: str,
        *,
        field: str,
        canonical_group_name: str | None = None,
        address_types: frozenset[SdwanAddrObjectType] = frozenset(),
        canonical_value: str | None = None,
        allow_unselected: bool = False,
    ) -> int | None:
        result = self.mapping_result(entity_type, entity_id)
        catalog = {
            MappingEntityType.ADDR: self.addresses,
            MappingEntityType.SERVICE: self.services,
            MappingEntityType.ZONE: self.zones,
        }[entity_type]
        selected = result.selected_sdwan_entity_id if result is not None else None
        if selected is None and result is not None and address_types:
            candidates = {
                candidate.sdwan_entity_id
                for candidate in result.candidates or []
                if candidate.strategy == CandidateMatchStrategy.EXACT_VALUE
                and candidate.sdwan_entity_id in self.addresses
                and self.addresses[candidate.sdwan_entity_id].type in address_types
            }
            if len(candidates) == 1:
                selected = candidates.pop()
        item = catalog.get(selected) if selected is not None else None
        draft.mappings.append(
            NatOperandMapping(
                role,
                entity_type,
                name,
                result,
                self.catalog_index.get_display_entity(
                    entity_type=entity_type, sdwan_entity_id=selected
                )
                if selected is not None and item is not None
                else None,
                field,
                canonical_group_name,
                canonical_value,
            )
        )
        if item is None and (selected is not None or not allow_unselected):
            context = (
                f"{canonical_group_name} → {name}" if canonical_group_name else name
            )
            requirement = _FIELD_REQUIREMENTS[field]
            draft.needs_mapping.append(
                f"Сопоставьте «{context}» с объектом CSP в поле {role} (LLD {requirement})."
            )
        return selected if item is not None else None

    def _address_ref(self, address_id: int) -> NatAddressRef:
        obj = self.addresses[address_id]
        return {"id": obj.id, "type": obj.type.value}
