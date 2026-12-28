from ipaddress import IPv4Address, IPv4Interface
from uuid import UUID

from app.integrations.sdwan_csp_api.gateways.enums import SdwanAddrObjectType
from app.modules.canonical.nat.application.dto import CanonicalNatTranslationHydratedDTO
from app.modules.canonical.nat.domain.enums import (
    NatAddressMode,
    NatAddressSource,
    NatOperandRole,
    NatPortMode,
    NatStaticMapping,
    NatTranslationSide,
    NatTranslationTrigger,
)
from app.modules.mapping.application.nat.catalog import NatCatalogResolution
from app.modules.mapping.application.nat.models import (
    NatAddressRef,
    NatConditions,
    NatRewrite,
    NatRewriteMode,
    NatRuleProjection,
    NatSingleHostRange,
)
from app.modules.mapping.application.nat.policy import (
    DYNAMIC_ADDRESS_TYPES,
    STATIC_ADDRESS_TYPES,
    find_single_host_range,
    interface_snat_mode,
    is_single_tcp_udp_port,
    static_address_shape,
    valid_snat_ports,
)
from app.modules.mapping.domain.enums import MappingEntityType
from app.modules.mapping.domain.exceptions import MappingModuleNotFoundError
from app.modules.mapping.ports.canonical_reader.schemas import (
    CanonicalAddrObject,
    CanonicalAddrObjKind,
)


class NatTranslationProjection:
    def __init__(self, catalog: NatCatalogResolution, paired_origins: set[UUID]) -> None:
        self.paired_origins = paired_origins
        self.catalog = catalog

    def project(
        self,
        draft: NatRuleProjection,
        side: NatTranslationSide,
        conditions: NatConditions,
    ) -> NatRewrite | None:
        rows = [row for row in draft.source.translations if row.side == side]
        if not rows:
            return None
        label = "SNAT" if side == NatTranslationSide.SOURCE else "DNAT"
        if len(rows) != 1 or rows[0].trigger != NatTranslationTrigger.ALWAYS:
            draft.limitations.append(
                f"Мигратор не поддерживает несколько вариантов трансляции или резервный вариант для {label}."
            )
            return NatRewrite("unsupported")
        row = rows[0]
        if self._has_pat_options(row):
            draft.limitations.append(
                f"Мигратор не поддерживает дополнительные параметры PAT для {label}."
            )

        if row.address_mode == NatAddressMode.PRESERVE:
            if row.port_mode != NatPortMode.PRESERVE:
                draft.limitations.append(
                    f"В режиме No translation нельзя изменять порт {label} (LLD FR.NAT.02.32, FR.NAT.02.38)."
                )
            return NatRewrite("no_translation")
        if interface_mode := interface_snat_mode(draft.source, row):
            return self._interface_rewrite(draft, row, interface_mode)
        if (
            side == NatTranslationSide.SOURCE
            and row.address_mode == NatAddressMode.DYNAMIC
            and row.address_source in (NatAddressSource.POOL, NatAddressSource.OBJECT)
        ):
            return self._dynamic_pool_rewrite(draft, row)
        if (
            row.address_mode == NatAddressMode.STATIC
            and row.address_source == NatAddressSource.OBJECT
        ):
            target = self._translation_address(draft, label, row, STATIC_ADDRESS_TYPES)
            return self._static_rewrite(draft, row, target, label, conditions)
        draft.limitations.append(
            f"Мигратор не поддерживает {label} с параметрами {row.address_mode}/{row.address_source}."
        )
        return NatRewrite("unsupported")

    def _translation_address(
        self,
        draft: NatRuleProjection,
        label: str,
        row: CanonicalNatTranslationHydratedDTO,
        types: frozenset[SdwanAddrObjectType],
    ) -> NatAddressRef | None:
        if row.target_object_id is None:
            return None
        role = f"{label} translated address"
        try:
            is_group = self.catalog.addr_index.is_group(row.target_object_id)
        except MappingModuleNotFoundError:
            draft.limitations.append(f"Для поля {role} не найден исходный объект {row.target_object_id}.")
            return None
        if is_group:
            draft.limitations.append(
                f"Для {label} нужен один объект трансляции, указана группа или пул (LLD FR.NAT.02.28, FR.NAT.02.34)."
            )
            return None
        refs = self.catalog.resolve_addresses(
            draft, role, row.target_object_id, label.lower(), types
        )
        if refs and refs[0]["type"] not in types:
            draft.limitations.append(
                f"Выберите для {role} объект допустимого типа (LLD FR.NAT.02.28, FR.NAT.02.34) — {', '.join(sorted(types))}"
            )
            return None
        return refs[0] if refs else None

    @staticmethod
    def _has_pat_options(row: CanonicalNatTranslationHydratedDTO) -> bool:
        return any(
            (
                row.pat_round_robin,
                row.pat_flat,
                row.pat_extended,
                row.pat_include_reserve,
                row.pat_block_allocation,
                row.pat_block_assignment,
                row.pat_block_size,
                row.pat_max_blocks_per_host,
            )
        )

    def _interface_rewrite(
        self,
        draft: NatRuleProjection,
        row: CanonicalNatTranslationHydratedDTO,
        mode: NatRewriteMode,
    ) -> NatRewrite:
        if row.interface_ip_version not in (None, 4):
            draft.limitations.append("Мигратор не поддерживает IPv6-адрес интерфейса в SNAT.")
        return NatRewrite(mode, ports=self._snat_ports(draft, row))

    def _snat_ports(
        self, draft: NatRuleProjection, row: CanonicalNatTranslationHydratedDTO
    ) -> tuple[int, int] | None:
        draft.can_edit_snat_ports = True
        rule_id = draft.source.rule.id
        if rule_id in self.catalog.scope.snat_pat_ports:
            draft.snat_ports = self.catalog.scope.snat_pat_ports[rule_id]
            return draft.snat_ports
        match row.port_mode:
            case NatPortMode.PRESERVE:
                return None
            case NatPortMode.FIXED:
                low = high = row.fixed_port
            case NatPortMode.ALLOCATE:
                low, high = row.allocate_port_from, row.allocate_port_to
                if low is None and high is None:
                    return None
            case _:
                low = high = None
        if (
            low is None
            or high is None
            or not valid_snat_ports(
                low, high, is_range=row.port_mode == NatPortMode.ALLOCATE
            )
        ):
            draft.limitations.append(
                "Для SNAT задайте порт или возрастающий диапазон от 5700 до 65535 (LLD RR.NAT.10, FR.NAT.02.31)."
            )
            return None
        draft.snat_ports = (low, high)
        return draft.snat_ports

    def _dynamic_pool_rewrite(
        self, draft: NatRuleProjection, row: CanonicalNatTranslationHydratedDTO
    ) -> NatRewrite:
        target = self._dynamic_address(draft, row)
        return NatRewrite("dynamic", target, self._snat_ports(draft, row))

    def _dynamic_address(
        self, draft: NatRuleProjection, row: CanonicalNatTranslationHydratedDTO
    ) -> NatAddressRef | None:
        if row.target_object_id is None:
            draft.limitations.append(
                "Для Dynamic SNAT не задан диапазон адресов трансляции (LLD FR.NAT.02.28)."
            )
            return None
        try:
            source = self.catalog.addr_index.get(row.target_object_id)
        except MappingModuleNotFoundError:
            draft.limitations.append(f"Не найден адресный объект для SNAT ({row.target_object_id}).")
            return None
        if source.kind != CanonicalAddrObjKind.HOST:
            return self._translation_address(draft, "SNAT", row, DYNAMIC_ADDRESS_TYPES)
        return self._dynamic_host_address(draft, source)

    def _dynamic_host_address(
        self, draft: NatRuleProjection, source: CanonicalAddrObject
    ) -> NatAddressRef | None:
        selected_id = self.catalog.resolve_entity(
            draft,
            "SNAT translated address",
            MappingEntityType.ADDR,
            source.id,
            source.name,
            field="snat",
            canonical_value=source.cidr,
            allow_unselected=True,
        )
        if selected_id is not None:
            selected = self.catalog.addresses[selected_id]
            if selected.type == SdwanAddrObjectType.IP_RANGE:
                return {"id": selected.id, "type": selected.type.value}
            if selected.type != SdwanAddrObjectType.HOST or selected.host is None:
                draft.limitations.append(
                    "Для Dynamic SNAT выберите диапазон IP или Host для создания диапазона (LLD FR.NAT.02.28)."
                )
                return None
            host = selected.host
        else:
            result = self.catalog.mapping_result(MappingEntityType.ADDR, source.id)
            if result is not None and result.selected_sdwan_entity_id is not None:
                return None
            try:
                interface = IPv4Interface(source.cidr or "")
                if interface.network.prefixlen != 32:
                    raise ValueError("Expected an IPv4 host")
            except ValueError:
                draft.limitations.append(
                    "Для формирования диапазона Dynamic SNAT мигратору нужен корректный IPv4-адрес."
                )
                return None
            host = interface.ip

        return self._single_host_range(draft, host)

    def _single_host_range(
        self, draft: NatRuleProjection, host: IPv4Address
    ) -> NatAddressRef | None:
        existing = find_single_host_range(self.catalog.addresses.values(), host)
        draft.snat_host_range = NatSingleHostRange(host, needs_creation=existing is None)
        if existing is not None:
            return {"id": existing.id, "type": existing.type.value}
        return None

    def _many_to_one_host(
        self,
        draft: NatRuleProjection,
        row: CanonicalNatTranslationHydratedDTO,
        target: NatAddressRef,
        conditions: NatConditions,
    ) -> IPv4Address | None:
        # A dynamic pool cannot implement the inverse of a static mapping.
        rule = draft.source.rule
        if (
            rule.reverse_of_rule_id is not None
            or rule.id in self.paired_origins
            or row.side != NatTranslationSide.SOURCE
            or row.static_mapping != NatStaticMapping.REAL_TO_MAPPED
            or row.port_mode != NatPortMode.PRESERVE
            or row.target_object_id is None
            or len(conditions.src_addresses) != 1
            or "src_address" in draft.field_issues
            or not any(
                other.side == NatTranslationSide.DESTINATION
                and other.address_mode == NatAddressMode.STATIC
                for other in draft.source.translations
            )
        ):
            return None
        sources = [
            op.target_object_id for op in draft.source.operands
            if op.role == NatOperandRole.SRC_OBJECT
        ]
        if len(sources) != 1 or sources[0] is None:
            return None
        source = self.catalog.addr_index.get(sources[0])
        translated = self.catalog.addr_index.get(row.target_object_id)
        prefix = self.catalog.addresses[conditions.src_addresses[0]["id"]].prefix
        host = self.catalog.addresses[target["id"]].host
        if (
            source.kind == CanonicalAddrObjKind.SUBNET
            and translated.kind == CanonicalAddrObjKind.HOST
            and prefix is not None and prefix.num_addresses > 1
            and source.cidr == str(prefix)
            and host is not None and translated.cidr == f"{host}/32"
        ):
            return host
        return None

    def _static_rewrite(
        self,
        draft: NatRuleProjection,
        row: CanonicalNatTranslationHydratedDTO,
        target: NatAddressRef | None,
        label: str,
        conditions: NatConditions,
    ) -> NatRewrite:
        if target is None and row.target_object_id is None:
            draft.limitations.append(
                f"Для статического {label} отсутствует адрес трансляции (LLD FR.NAT.02.06)."
            )
        if row.static_mapping not in (
            None,
            NatStaticMapping.REAL_TO_MAPPED,
            NatStaticMapping.MAPPED_TO_REAL,
        ):
            draft.limitations.append(
                f"Мигратор не поддерживает статическое сопоставление {row.static_mapping} для {label}."
            )
        if target and (host := self._many_to_one_host(draft, row, target, conditions)):
            draft.snat_note = (
                f"Static SNAT заменён на Dynamic SNAT для трансляции подсети в {host} "
                "(LLD RR.NAT.04). Порт источника может измениться."
            )
            draft.target["description"] = "\n".join(
                filter(None, (draft.target["description"], draft.snat_note))
            )
            return NatRewrite(
                "dynamic", self._single_host_range(draft, host), self._snat_ports(draft, row)
            )
        addresses = self._static_match_addresses(
            draft, row.side, label, target, conditions
        )
        ports = None
        if row.port_mode != NatPortMode.PRESERVE:
            if row.side == NatTranslationSide.SOURCE:
                draft.limitations.append("Статический SNAT не поддерживает замену порта (LLD FR.NAT.02.32).")
            else:
                ports = self._validate_dnat_port(
                    draft, row, addresses, target, conditions.service_ids
                )
        return NatRewrite("static", target, ports)

    def _static_match_addresses(
        self,
        draft: NatRuleProjection,
        side: NatTranslationSide,
        label: str,
        target: NatAddressRef | None,
        conditions: NatConditions,
    ) -> list[NatAddressRef]:
        object_role, field_name = (
            (NatOperandRole.SRC_OBJECT, "src_address")
            if side == NatTranslationSide.SOURCE
            else (NatOperandRole.DST_OBJECT, "dst_address")
        )
        addresses = (
            conditions.src_addresses
            if side == NatTranslationSide.SOURCE
            else conditions.dst_addresses
        )
        if field_name in draft.field_issues:
            return addresses
        objects = [
            row.target_object_id
            for row in draft.source.operands
            if row.role == object_role and row.target_object_id is not None
        ]
        with draft.track_field(field_name):
            if (
                len(objects) != 1
                or len(addresses) != 1
                or any(
                    self.catalog.addr_index.is_group(obj_id)
                    or self.catalog.addr_index.get(obj_id).kind
                    == CanonicalAddrObjKind.ANY_ADDR
                    for obj_id in objects
                )
            ):
                draft.limitations.append(
                    f"Для статического {label} выберите один адресный объект. Группы и Any недоступны (LLD RR.NAT.03)."
                )
                return addresses
            original = self.catalog.addresses[addresses[0]["id"]]
            if original.type not in STATIC_ADDRESS_TYPES:
                draft.limitations.append(
                    f"Для статического {label} нужен хост, префикс или диапазон IP (LLD RR.NAT.03)."
                )
            elif target is not None:
                translated = self.catalog.addresses[target["id"]]
                before = static_address_shape(original)
                after = static_address_shape(translated)
                if before != after:
                    requirement = "RR.NAT.04" if side == NatTranslationSide.SOURCE else "RR.NAT.05"
                    draft.limitations.append(
                        f"Статический {label} требует совпадения по типу и размеру (LLD {requirement}). "
                        f"Выбрано {before[0].value} ({before[1]} IP) → {after[0].value} ({after[1]} IP). "
                        "Проверьте, можно ли сохранить соответствие адресов один к одному."
                    )
        return addresses

    def _validate_dnat_port(
        self,
        draft: NatRuleProjection,
        row: CanonicalNatTranslationHydratedDTO,
        addresses: list[NatAddressRef],
        target: NatAddressRef | None,
        service_ids: list[int],
    ) -> tuple[int, int] | None:
        if (target is not None and target["type"] != SdwanAddrObjectType.HOST) or any(
            ref["type"] != SdwanAddrObjectType.HOST for ref in addresses
        ):
            draft.limitations.append(
                "Для замены порта DNAT оба адреса должны быть хостами (LLD FR.NAT.02.38)."
            )
        if (
            row.port_mode != NatPortMode.FIXED
            or row.fixed_port is None
            or not (1 <= row.fixed_port <= 65535)
        ):
            draft.limitations.append(
                "Для DNAT задайте один порт от 1 до 65535 (LLD FR.NAT.02.37, FR.NAT.02.38)."
            )
        if "service" not in draft.field_issues:
            services = [self.catalog.services[service_id] for service_id in service_ids]
            with draft.track_field("service"):
                if len(services) != 1 or not is_single_tcp_udp_port(services[0]):
                    draft.limitations.append(
                        "Для замены порта DNAT выберите один сервис TCP или UDP с одним портом (LLD RR.NAT.06, FR.NAT.02.38)."
                    )
        if row.port_mode == NatPortMode.FIXED and row.fixed_port is not None:
            if 1 <= row.fixed_port <= 65535:
                return row.fixed_port, row.fixed_port
        return None
