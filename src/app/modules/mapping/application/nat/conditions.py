from collections.abc import Iterable
from uuid import UUID

from app.integrations.sdwan_csp_api.gateways.enums import SdwanServiceL4Proto
from app.modules.canonical.nat.application.dto import CanonicalNatRuleOperandHydratedDTO
from app.modules.canonical.nat.domain.enums import (
    NatAddressMode,
    NatOperandOperator,
    NatOperandRole,
    NatTranslationSide,
)
from app.modules.mapping.application.nat.catalog import NatCatalogResolution
from app.modules.mapping.application.nat.models import (
    NatAddressRef,
    NatConditions,
    NatRuleProjection,
)
from app.modules.mapping.application.nat.policy import STATIC_ADDRESS_TYPES
from app.modules.mapping.domain.enums import MappingEntityType
from app.modules.mapping.domain.nat_scope import (
    NatInterfaceZoneTarget,
    interface_zone_targets,
    is_dnat_only,
)

_CONDITION_FIELD_BY_ROLE = {
    NatOperandRole.INGRESS_ZONE: "src_zone",
    NatOperandRole.INGRESS_INTERFACE: "src_zone",
    NatOperandRole.ROUTED_EGRESS_ZONE: "dst_zone",
    NatOperandRole.ROUTED_EGRESS_INTERFACE: "dst_zone",
    NatOperandRole.SRC_OBJECT: "src_address",
    NatOperandRole.SRC_INTERFACE_ADDRESS: "src_address",
    NatOperandRole.DST_OBJECT: "dst_address",
    NatOperandRole.DST_INTERFACE_ADDRESS: "dst_address",
    NatOperandRole.SERVICE: "service",
    NatOperandRole.PROTOCOL: "service",
    NatOperandRole.DST_PORT: "service",
    NatOperandRole.SRC_PORT: "service",
}


class NatConditionsProjection:
    def __init__(self, catalog: NatCatalogResolution) -> None:
        self.catalog = catalog
        self.scope = catalog.scope
        self.source_zones = {zone.id: zone.name for zone in self.scope.entities.zones}

    def project(
        self, draft: NatRuleProjection, *, bidirectional: bool
    ) -> NatConditions:
        for operand in draft.source.operands:
            if operand.operator != NatOperandOperator.IN:
                draft.limitations.append(
                    f"Мигратор не поддерживает оператор {operand.operator} для поля {operand.role}."
                )
                if key := _CONDITION_FIELD_BY_ROLE.get(operand.role):
                    draft.field_issues[key] = "limited"
            if operand.role == NatOperandRole.IP_VERSION and operand.ip_version != 4:
                draft.limitations.append(
                    f"Мигратор не может сопоставить IPv{operand.ip_version} с каталогом IPv4."
                )
        with draft.track_field("src_zone"):
            src_zones = self._zone_condition(draft, NatTranslationSide.SOURCE)
        with draft.track_field("src_address"):
            src_addresses = self._address_condition(draft, NatTranslationSide.SOURCE)
        with draft.track_field("dst_zone"):
            dst_zones = self._zone_condition(draft, NatTranslationSide.DESTINATION)
        with draft.track_field("dst_address"):
            dst_addresses = self._address_condition(
                draft, NatTranslationSide.DESTINATION
            )
        with draft.track_field("service"):
            # RR.NAT.11 disallows a service restriction. CSP still requires one Any ID.
            services = self._service_condition(draft)
            if bidirectional and (
                len(services) != 1
                or self.catalog.services[services[0]].l4_proto
                != SdwanServiceL4Proto.ANY
            ):
                draft.limitations.append(
                    "Для Bidirectional нужен ровно один сервис Any из каталога CSP "
                    "(LLD RR.NAT.11, FR.NAT.02.46, API invalid-bidir-service-count)."
                )
        return NatConditions(
            src_zones, dst_zones, src_addresses, dst_addresses, services
        )

    def _zone_condition(
        self, draft: NatRuleProjection, side: NatTranslationSide
    ) -> list[int]:
        zone_role, interface_role = (
            (NatOperandRole.INGRESS_ZONE, NatOperandRole.INGRESS_INTERFACE)
            if side == NatTranslationSide.SOURCE
            else (
                NatOperandRole.ROUTED_EGRESS_ZONE,
                NatOperandRole.ROUTED_EGRESS_INTERFACE,
            )
        )
        roles = {row.role for row in draft.source.operands}
        if side == NatTranslationSide.DESTINATION and is_dnat_only(draft.source):
            if roles.intersection((zone_role, interface_role)):
                draft.limitations.append(
                    "В ASA задано условие на выходной интерфейс или зону. DNAT в CSP не учитывает зону назначения (LLD RR.NAT.08)."
                )
            return []
        if zone_role in roles and interface_role in roles:
            draft.limitations.append(
                f"Мигратор не может одновременно сопоставить зону и интерфейс ({side.value})."
            )
        targets = interface_zone_targets(draft.source)
        ids = {
            zone_id
            for target in targets
            if target.role == interface_role
            for zone_id in self._interface_zones(draft, target, side)
        }
        for row in draft.source.operands:
            if row.operator == NatOperandOperator.IN and row.role == zone_role:
                selected = self._select_zone(draft, row, side)
                if selected is not None:
                    ids.add(selected)
        return sorted(ids)

    def _interface_zones(
        self,
        draft: NatRuleProjection,
        target: NatInterfaceZoneTarget,
        side: NatTranslationSide,
    ) -> tuple[int, ...]:
        confirmed = self.scope.interface_zones.get(target.id, ())
        if confirmed and all(zone_id in self.catalog.zones for zone_id in confirmed):
            return confirmed
        label, requirement = (
            ("источника", "FR.NAT.02.15")
            if side == NatTranslationSide.SOURCE
            else ("назначения", "FR.NAT.02.16")
        )
        if target.is_any:
            draft.needs_mapping.append(
                f"В ASA интерфейс {label} — Any. Выберите зоны в правиле или "
                f"назначьте все зоны через Auto-create unresolved (LLD {requirement})."
            )
        else:
            draft.needs_mapping.append(
                f"Выберите зону {label} для интерфейса {target.interface_name} (LLD {requirement})."
            )
        return ()

    def _select_zone(
        self,
        draft: NatRuleProjection,
        row: CanonicalNatRuleOperandHydratedDTO,
        side: NatTranslationSide,
    ) -> int | None:
        zone_id = row.target_zone_id
        if zone_id is None:
            draft.limitations.append(
                f"В условии {side.value} отсутствует ссылка на зону Canonical."
            )
            return None
        return self.catalog.resolve_entity(
            draft,
            f"{side.value.title()} zone",
            MappingEntityType.ZONE,
            zone_id,
            self.source_zones.get(zone_id, str(zone_id)),
            field="src_zone" if side == NatTranslationSide.SOURCE else "dst_zone",
        )

    def _address_condition(
        self, draft: NatRuleProjection, side: NatTranslationSide
    ) -> list[NatAddressRef]:
        object_role, interface_role = (
            (NatOperandRole.SRC_OBJECT, NatOperandRole.SRC_INTERFACE_ADDRESS)
            if side == NatTranslationSide.SOURCE
            else (NatOperandRole.DST_OBJECT, NatOperandRole.DST_INTERFACE_ADDRESS)
        )
        rows = [
            row
            for row in draft.source.operands
            if row.role in (object_role, interface_role)
        ]
        role = f"{side.value.title()} address"
        references: list[UUID] = []
        for row in rows:
            if row.operator != NatOperandOperator.IN:
                continue
            if row.role == interface_role:
                draft.limitations.append(
                    f"Поле {role} содержит адрес интерфейса ASA. Мигратору нужен адресный объект."
                )
            elif row.target_object_id is not None:
                references.append(row.target_object_id)
            else:
                draft.limitations.append(f"Для поля {role} не указан объект Canonical.")
        if not rows and self.scope.any_address_id is not None:
            references.append(self.scope.any_address_id)
        address_types = (
            STATIC_ADDRESS_TYPES
            if any(
                row.side == side and row.address_mode == NatAddressMode.STATIC
                for row in draft.source.translations
            )
            else frozenset()
        )
        field = "src_address" if side == NatTranslationSide.SOURCE else "dst_address"
        return self._unique_refs(
            ref
            for entity_id in references
            for ref in self.catalog.resolve_addresses(
                draft, role, entity_id, field, address_types
            )
        )

    def _service_condition(self, draft: NatRuleProjection) -> list[int]:
        direct = [
            row for row in draft.source.operands if row.role == NatOperandRole.SERVICE
        ]
        source_ports = [
            str(row.port_from)
            if row.port_from == row.port_to
            else f"{row.port_from}–{row.port_to}"
            for row in draft.source.operands
            if row.role == NatOperandRole.SRC_PORT and row.port_from is not None
        ]
        if source_ports:
            draft.limitations.append(
                f"В ASA задан порт источника ({', '.join(source_ports)}). "
                "В текущей модели Service мигратор задаёт только порт назначения. "
                "При замене направления порта правило совпадёт с другим трафиком. "
                "LLD FR.NAT.02.20 описывает выбор сервиса, но не задаёт способ указать порт источника."
            )
        elif not self._has_exact_service_conditions(draft):
            draft.limitations.append(
                "Мигратор не может сохранить исходные условия по протоколу и портам через объект Service (LLD FR.NAT.02.20)."
            )
        references = (
            [
                row.target_object_id
                for row in direct
                if row.target_object_id is not None
                and row.operator == NatOperandOperator.IN
            ]
            if direct
            else self.scope.rule_service_ids.get(draft.source.rule.id, ())
        )
        return list(
            dict.fromkeys(
                selected
                for entity_id in references
                for selected in self.catalog.resolve_services(draft, entity_id)
            )
        )

    def _has_exact_service_conditions(self, draft: NatRuleProjection) -> bool:
        rows = draft.source.operands
        direct = [row for row in rows if row.role == NatOperandRole.SERVICE]
        if direct:
            return all(
                row.target_object_id is not None
                and row.operator == NatOperandOperator.IN
                for row in direct
            ) and not any(
                row.role
                in (
                    NatOperandRole.PROTOCOL,
                    NatOperandRole.SRC_PORT,
                    NatOperandRole.DST_PORT,
                )
                for row in rows
            )
        return draft.source.rule.id in self.scope.rule_service_ids

    @staticmethod
    def _unique_refs(refs: Iterable[NatAddressRef]) -> list[NatAddressRef]:
        return list({(ref["id"], ref["type"]): ref for ref in refs}.values())
