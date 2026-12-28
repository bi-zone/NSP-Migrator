import re
from collections.abc import Iterable
from ipaddress import IPv4Address
from typing import Literal

from app.integrations.sdwan_csp_api.gateways.enums import (
    SdwanAddrObjectType,
    SdwanDeviceObjectType,
    SdwanServiceL4Proto,
    SdwanZoneType,
)
from app.integrations.sdwan_csp_api.gateways.models import (
    SdwanAddrObject,
    SdwanService,
    SdwanZone,
)
from app.modules.canonical.nat.application.dto import (
    CanonicalNatRuleDetailDTO,
    CanonicalNatTranslationHydratedDTO,
)
from app.modules.canonical.nat.domain.enums import (
    NatAddressMode,
    NatAddressSource,
    NatOperandOperator,
    NatOperandRole,
    NatTranslationSide,
)
from app.modules.mapping.application.nat.models import (
    NatConditions,
    NatRewrite,
    NatRuleProjection,
)
from app.modules.mapping.domain.enums import MappingScopeRulesPriority
from app.modules.mapping.domain.exceptions import MappingModuleDomainValidationError
from app.modules.mapping.domain.nat_scope import NatMappingScope

NAT_PORT_RANGE = re.compile(r"([0-9]{1,5})(?:-([0-9]{1,5}))?")

INTERFACE_ZONE_TYPES = frozenset({SdwanZoneType.LAN, SdwanZoneType.WAN})
STATIC_ADDRESS_TYPES = frozenset(
    {
        SdwanAddrObjectType.HOST,
        SdwanAddrObjectType.PREFIX,
        SdwanAddrObjectType.IP_RANGE,
    }
)
DYNAMIC_ADDRESS_TYPES = frozenset({SdwanAddrObjectType.IP_RANGE})
GROUP_NAT_TYPES = frozenset({"snat", "dnat"})
GROUP_MODES = {
    "snat": frozenset({"no_translation", "in_iface", "out_iface"}),
    "dnat": frozenset({"no_translation"}),
}


def interface_snat_mode(
    detail: CanonicalNatRuleDetailDTO, row: CanonicalNatTranslationHydratedDTO
) -> Literal["in_iface", "out_iface"] | None:
    if (
        row.side != NatTranslationSide.SOURCE
        or row.address_mode != NatAddressMode.DYNAMIC
    ):
        return None
    if row.address_source == NatAddressSource.ROUTED_EGRESS_INTERFACE:
        return "out_iface"
    if row.address_source == NatAddressSource.INGRESS_INTERFACE:
        return "in_iface"
    if (
        row.address_source != NatAddressSource.INTERFACE
        or row.target_interface_id is None
    ):
        return None
    if row.target_interface_id == detail.rule.egress_override_interface_id or any(
        operand.role == NatOperandRole.ROUTED_EGRESS_INTERFACE
        and operand.target_interface_id == row.target_interface_id
        for operand in detail.operands
    ):
        return "out_iface"
    if {
        operand.target_interface_id
        for operand in detail.operands
        if operand.role == NatOperandRole.INGRESS_INTERFACE
        and operand.operator == NatOperandOperator.IN
    } == {row.target_interface_id}:
        return "in_iface"
    return None


INTERFACE_ZONE_ROLE = {
    "in_iface": NatOperandRole.INGRESS_INTERFACE,
    "out_iface": NatOperandRole.ROUTED_EGRESS_INTERFACE,
}


def static_address_shape(address: SdwanAddrObject) -> tuple[SdwanAddrObjectType, int]:
    if address.prefix is not None:
        return address.type, address.prefix.num_addresses
    if address.ip_range_from is not None and address.ip_range_to is not None:
        return address.type, int(address.ip_range_to) - int(address.ip_range_from) + 1
    return address.type, 1


def is_single_tcp_udp_port(service: SdwanService) -> bool:
    return (
        service.l4_proto in (SdwanServiceL4Proto.TCP, SdwanServiceL4Proto.UDP)
        and service.ranges is not None
        and len(service.ranges) == 1
        and service.ranges[0][0] == service.ranges[0][1]
    )


SNAT_PORT_MODES = frozenset({"dynamic", "in_iface", "out_iface"})


def valid_snat_ports(first: int, last: int, *, is_range: bool) -> bool:
    return 5700 <= first <= last <= 65535 and (not is_range or first < last)


def parse_snat_ports(value: str) -> tuple[int, int] | None:
    normalized = "".join(value.split())
    if not normalized:
        return None
    match = NAT_PORT_RANGE.fullmatch(normalized)
    if match:
        first = int(match[1])
        last = int(match[2]) if match[2] else first
        if valid_snat_ports(first, last, is_range=match[2] is not None):
            return first, last
    raise MappingModuleDomainValidationError(
        "Enter one SNAT port or an ascending range in 5700–65535, or leave it blank"
    )


def find_single_host_range(
    addresses: Iterable[SdwanAddrObject], host: IPv4Address
) -> SdwanAddrObject | None:
    return min(
        (
            address
            for address in addresses
            if address.type == SdwanAddrObjectType.IP_RANGE
            and address.ip_range_from == address.ip_range_to == host
        ),
        key=lambda address: address.id,
        default=None,
    )


def nat_target_has_local_priority(
    target_type: SdwanDeviceObjectType, *, is_cluster: bool
) -> bool:
    return is_cluster or target_type == SdwanDeviceObjectType.DEVICE


def validate_nat_placement(
    target_type: SdwanDeviceObjectType,
    priority: MappingScopeRulesPriority,
    *,
    is_cluster: bool,
) -> None:
    if nat_target_has_local_priority(target_type, is_cluster=is_cluster):
        if priority != MappingScopeRulesPriority.LOCAL:
            raise MappingModuleDomainValidationError(
                "NAT placement for Device or Cluster must be LOCAL"
            )
    elif priority == MappingScopeRulesPriority.LOCAL:
        raise MappingModuleDomainValidationError(
            "NAT placement for group must be PRE or POST"
        )


def validate_target_policy(
    scope: NatMappingScope,
    zones: dict[int, SdwanZone],
    draft: NatRuleProjection,
    conditions: NatConditions,
    nat_type: str | None,
    snat: NatRewrite | None,
    dnat: NatRewrite | None,
) -> None:
    _validate_interface_zones(zones, draft, conditions, snat)
    required = [
        ("src_zone", "зона источника", bool(conditions.src_zones)),
        ("src_address", "адрес источника", bool(conditions.src_addresses)),
        ("dst_address", "адрес назначения", bool(conditions.dst_addresses)),
        ("service", "сервис", bool(conditions.service_ids)),
    ]
    if nat_type in ("snat", "twice", "bidir"):
        required.append(
            ("dst_zone", "зона назначения для SNAT", bool(conditions.dst_zones))
        )
    for field, label, populated in required:
        if not populated and field not in draft.field_issues:
            with draft.track_field(field):
                draft.needs_mapping.append(
                    f"Не заполнено обязательное поле «{label}» (LLD FR.NAT.02.06)."
                )
    if not nat_target_has_local_priority(
        scope.target_type, is_cluster=scope.is_cluster
    ):
        with draft.track_field("nat_type"):
            if nat_type is not None and nat_type not in GROUP_NAT_TYPES:
                draft.limitations.append(
                    "Для Device Group и Global доступны только SNAT и DNAT (LLD RR.NAT.09)."
                )
        _validate_group_modes(draft, snat, dnat)
        if snat is not None and snat.mode not in GROUP_MODES["snat"]:
            draft.can_edit_snat_ports = False


def _validate_interface_zones(
    zones: dict[int, SdwanZone],
    draft: NatRuleProjection,
    conditions: NatConditions,
    snat: NatRewrite | None,
) -> None:
    if snat is None or snat.mode not in ("in_iface", "out_iface"):
        return
    ingress = snat.mode == "in_iface"
    field = "src_zone" if ingress else "dst_zone"
    ids = conditions.src_zones if ingress else conditions.dst_zones
    if not ids and field in draft.field_issues:
        return
    invalid = [
        zones[zone_id].name
        for zone_id in ids
        if zones[zone_id].type not in INTERFACE_ZONE_TYPES
    ]
    if not ids or invalid:
        interface = "Input" if ingress else "Output"
        side = "источника" if ingress else "назначения"
        message = f"Для SNAT в режиме {interface} interface нужна зона {side} LAN или WAN (LLD FR.NAT.02.27)"
        if invalid:
            message += f". Несовместимые зоны · {', '.join(invalid)}"
        with draft.track_field(field):
            draft.limitations.append(message)


def _validate_group_modes(
    draft: NatRuleProjection, snat: NatRewrite | None, dnat: NatRewrite | None
) -> None:
    for side, rewrite in (("snat", snat), ("dnat", dnat)):
        if (
            rewrite is None
            or rewrite.mode in GROUP_MODES[side]
            or rewrite.mode == "unsupported"
        ):
            continue
        with draft.track_field(side):
            draft.limitations.append(
                f"Режим {side.upper()} {rewrite.mode} недоступен для Device Group и Global (LLD RR.NAT.01)."
            )
