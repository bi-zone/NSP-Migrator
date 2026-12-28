from uuid import NAMESPACE_OID, UUID, uuid5

from app.modules.canonical.nat.application.dto import CanonicalNatRuleDetailDTO
from app.modules.canonical.nat.domain.enums import NatOperandOperator, NatOperandRole
from app.modules.mapping.ports.canonical_reader.schemas import (
    CanonicalService,
    CanonicalServiceKind,
)


def collect_nat_services(
    rules: tuple[CanonicalNatRuleDetailDTO, ...],
) -> tuple[list[CanonicalService], dict[UUID, tuple[UUID, ...]]]:
    services: dict[UUID, CanonicalService] = {}
    rule_service_ids: dict[UUID, tuple[UUID, ...]] = {}
    for detail in rules:
        signatures = nat_service_signatures(detail)
        if signatures is None:
            continue
        resolved = [
            CanonicalService(
                id=uuid5(NAMESPACE_OID, f"nat-service/{kind}/{low}/{high}"),
                kind=kind,
                name=f"{kind.upper()}/{low}-{high}"
                if low is not None
                else "Any service",
                protocol=kind.value if low is not None else None,
                port_from=low,
                port_to=high,
            )
            for kind, low, high in signatures
        ]
        services.update({service.id: service for service in resolved})
        rule_service_ids[detail.rule.id] = tuple(service.id for service in resolved)
    return list(services.values()), rule_service_ids


def nat_service_signatures(
    detail: CanonicalNatRuleDetailDTO,
) -> list[tuple[CanonicalServiceKind, int | None, int | None]] | None:
    rows = detail.operands
    if len({row.clause_no for row in rows}) > 1:
        return None
    service_roles = {
        NatOperandRole.SERVICE,
        NatOperandRole.PROTOCOL,
        NatOperandRole.SRC_PORT,
        NatOperandRole.DST_PORT,
    }
    if any(
        row.operator != NatOperandOperator.IN
        for row in rows
        if row.role in service_roles
    ) or any(
        row.role in (NatOperandRole.SERVICE, NatOperandRole.SRC_PORT) for row in rows
    ):
        return None

    protocols = {
        row.protocol_number for row in rows if row.role == NatOperandRole.PROTOCOL
    }
    ports = {
        (row.port_from, row.port_to)
        for row in rows
        if row.role == NatOperandRole.DST_PORT
    }
    if not protocols:
        return None if ports else [(CanonicalServiceKind.ANY_SERVICE, None, None)]

    kinds = {6: CanonicalServiceKind.TCP, 17: CanonicalServiceKind.UDP}
    if not protocols <= kinds.keys():
        return None
    ranges: list[tuple[int, int]] = []
    for low, high in ports or {(0, 65535)}:
        if low is None or high is None or not 0 <= low <= high <= 65535:
            return None
        ranges.append((low, high))
    return [
        (kind, low, high)
        for proto, kind in kinds.items()
        if proto in protocols
        for low, high in sorted(ranges)
    ]
