from dataclasses import dataclass, replace
from fractions import Fraction
from ipaddress import IPv4Address
from typing import Any, TypeAlias

from app.integrations.sdwan_csp_api.gateways.enums import SdwanServiceL4Proto
from app.integrations.sdwan_csp_api.gateways.models import SdwanFullCatalog
from app.integrations.sdwan_csp_api.schemas import NatPolicyResponse
from app.modules.execute.domain.enums import RuleMatchStatus, SdwanRuleAction
from app.modules.execute.domain.value_objects import CoverageDetail, RuleBody
from app.modules.execute.services.rule_values_resolver import (
    AddressSpan,
    AddressValue,
    NormalizedRuleValues,
    ResolvedRuleValues,
    RuleValuesResolver,
    ServiceValue,
)

_PRIORITY = {"pre": 0, "local": 1, "post": 2}
_REWRITE_SIDES = {
    "snat": frozenset({"snat"}),
    "dnat": frozenset({"dnat"}),
    "twice": frozenset({"snat", "dnat"}),
    "bidir": frozenset({"snat", "dnat"}),
}


@dataclass(frozen=True, slots=True)
class NatMatch:
    status: RuleMatchStatus
    policy: NatPolicyResponse | None = None
    reason: str = ""
    coverage: tuple[CoverageDetail, ...] = ()
    conflict: bool = False
    wider_zones: tuple[str, ...] = ()


_RewriteEffect: TypeAlias = tuple[str, AddressSpan | int | None, tuple[int, int] | None]


@dataclass(frozen=True, slots=True)
class _Rewrite:
    mode: str
    address: AddressSpan | None
    ports: tuple[int, int] | None

    def effect(self, sources: frozenset[AddressValue]) -> _RewriteEffect:
        if self.mode == "static":
            if self.address is None or len(sources) != 1:
                raise ValueError(
                    "Для Static NAT нужен один объект с каждой стороны замены (LLD RR.NAT.03)."
                )
            source = next(iter(sources))
            if not isinstance(source, AddressSpan):
                raise ValueError(
                    "Для сравнения Static NAT мигратору нужен диапазон IPv4."
                )
            if source.end - source.start != self.address.end - self.address.start:
                raise ValueError(
                    "Размеры диапазонов Static NAT различаются (LLD RR.NAT.04, RR.NAT.05)."
                )
            return self.mode, self.address.start - source.start, self.ports
        return self.mode, self.address, self.ports


@dataclass(frozen=True, slots=True)
class _Rule:
    kind: str
    conditions: ResolvedRuleValues
    rewrites: dict[str, _Rewrite]
    effects: dict[str, _RewriteEffect]

    def stage(self, side: str) -> NormalizedRuleValues:
        conditions = self.conditions.normalized
        if side == "dnat":
            if self.kind == "bidir":
                translated = self.rewrites["snat"].address
                assert translated is not None
                return replace(
                    conditions,
                    src_zones=conditions.dst_zones,
                    dst_zones=frozenset(),
                    src_addresses=conditions.dst_addresses,
                    dst_addresses=frozenset({translated}),
                )
            return replace(conditions, dst_zones=frozenset())
        dnat = self.rewrites.get("dnat")
        if self.kind != "twice" or dnat is None or dnat.address is None:
            return conditions
        return replace(
            conditions,
            dst_addresses=frozenset({dnat.address}),
            services=(
                frozenset(
                    ServiceValue.port_range(service.proto, *dnat.ports)
                    for service in conditions.services
                )
                if dnat.ports is not None
                else conditions.services
            ),
        )


@dataclass(frozen=True, slots=True)
class _Existing:
    policy: NatPolicyResponse
    bucket: tuple[int, int]
    order: Fraction
    rule: _Rule | None
    error: str = ""


class NatRulesComparer:
    def __init__(
        self,
        catalog: SdwanFullCatalog,
        parents: list[str],
        policies: list[NatPolicyResponse],
    ) -> None:
        self._parents = parents
        self._resolver = RuleValuesResolver(
            zones=catalog.zones,
            services=catalog.services,
            address_objects=catalog.addr_objs,
            match_zones_by_id=True,
        )
        self._addresses = {address.id: address for address in catalog.addr_objs}
        self._policies = sorted(
            (self._existing(policy) for policy in policies),
            key=lambda entry: (entry.bucket, entry.order, entry.policy.policy_id),
        )
        positions = [(entry.bucket, entry.order) for entry in self._policies]
        if len(set(positions)) != len(positions):
            raise ValueError(
                "CSP returned NAT policies with indistinguishable positions"
            )

    def _bucket(self, parent: str, priority: str) -> tuple[int, int]:
        depth = self._parents.index(parent)
        return _PRIORITY[priority], -depth if priority == "post" else depth

    def _existing(self, policy: NatPolicyResponse) -> _Existing:
        if not policy.parents or policy.parents != self._parents[: len(policy.parents)]:
            raise ValueError(
                f"Unexpected NAT parent path for CSP policy #{policy.policy_id}"
            )
        bucket = self._bucket(policy.parents[-1], policy.priority)
        order = Fraction(policy.order)
        try:
            if policy.ambiguous:
                raise ValueError("CSP пометил эту политику как неоднозначную.")
            rule = self._resolve(policy.model_dump())
        except (ValueError, KeyError, TypeError) as exc:
            return _Existing(policy, bucket, order, None, str(exc))
        return _Existing(policy, bucket, order, rule)

    def compare(
        self, target: dict[str, Any], pending_host: IPv4Address | None
    ) -> NatMatch:
        try:
            planned = self._resolve(target, pending_host)
            bucket = self._bucket(target["parent"], target["priority"])
        except (ValueError, KeyError, TypeError) as exc:
            return NatMatch(RuleMatchStatus.MATCH_ERROR, reason=str(exc))

        return self._compare_existing(planned, bucket, active=target["activated"])

    def _compare_existing(
        self, planned: _Rule, bucket: tuple[int, int], *, active: bool
    ) -> NatMatch:
        first_cover = None
        for existing in self._policies:
            # A group listing omits descendant policies, so a later inherited
            # policy cannot prove coverage for the whole group.
            if existing.bucket > bucket and bucket[0] != _PRIORITY["local"]:
                break
            if existing.policy.activated != active:
                continue
            match = self._compare_policy(existing, planned, active=active)
            if match is None:
                continue
            if match.status == RuleMatchStatus.EXACT_MATCH:
                return match
            if match.status == RuleMatchStatus.COVERED_MATCH:
                first_cover = first_cover or match
                continue
            if first_cover:
                return first_cover
            if existing.bucket > bucket:
                break
            if match.conflict and self._already_at_target(planned, bucket, active):
                return replace(
                    match,
                    conflict=False,
                    reason=f"{match.reason} Эквивалентная политика уже есть на выбранном уровне.",
                )
            return match
        return first_cover or NatMatch(RuleMatchStatus.NEW)

    def _already_at_target(
        self, planned: _Rule, bucket: tuple[int, int], active: bool
    ) -> bool:
        return any(
            entry.bucket == bucket
            and entry.policy.activated == active
            and entry.rule is not None
            and self._exact(entry.rule, planned)
            for entry in self._policies
        )

    @staticmethod
    def _exact(existing: _Rule, planned: _Rule) -> bool:
        return (
            existing.kind == planned.kind
            and existing.effects == planned.effects
            and existing.conditions.normalized == planned.conditions.normalized
        )

    def _compare_policy(
        self, existing: _Existing, planned: _Rule, *, active: bool
    ) -> NatMatch | None:
        rule = existing.rule
        if rule is None:
            existing_sides = _REWRITE_SIDES.get(
                existing.policy.nat_type, _REWRITE_SIDES["twice"]
            )
            if active and not existing_sides.isdisjoint(planned.rewrites):
                return NatMatch(
                    RuleMatchStatus.MATCH_ERROR, existing.policy, existing.error
                )
            return None
        if self._exact(rule, planned):
            return NatMatch(RuleMatchStatus.EXACT_MATCH, existing.policy)
        if not active or not self._overlaps(rule, planned):
            return None
        if rule.kind == planned.kind and rule.effects == planned.effects:
            coverage = self._resolver.analyze_coverage(
                existing=rule.conditions, planned=planned.conditions
            )
            if coverage.is_covered:
                existing_values = rule.conditions.normalized
                planned_values = planned.conditions.normalized
                return NatMatch(
                    RuleMatchStatus.COVERED_MATCH,
                    existing.policy,
                    coverage=coverage.details,
                    wider_zones=tuple(
                        label
                        for label, existing_zones, planned_zones in (
                            (
                                "Source zones",
                                existing_values.src_zones,
                                planned_values.src_zones,
                            ),
                            (
                                "Destination zones",
                                existing_values.dst_zones,
                                planned_values.dst_zones,
                            ),
                        )
                        if existing_zones != planned_zones
                    ),
                )
        if self._incompatible_on_overlap(rule, planned):
            return NatMatch(
                RuleMatchStatus.MATCH_ERROR,
                existing.policy,
                "Политика выше по списку CSP может иначе обработать часть тех же пакетов.",
                conflict=True,
            )
        return None

    def _resolve(
        self, policy: dict[str, Any], pending_host: IPv4Address | None = None
    ) -> _Rule:
        kind = policy["nat_type"]
        sides = _REWRITE_SIDES.get(kind)
        if sides is None:
            raise ValueError(f"Мигратор не поддерживает тип NAT «{kind}».")
        if any(policy.get(side) for side in _REWRITE_SIDES["twice"] - sides):
            raise ValueError("Трансляция не соответствует типу NAT (LLD FR.NAT.02.24).")
        conditions = self._conditions(policy, kind)
        normalized = conditions.normalized

        # The create payload omits the DNAT half, while reads may expand it.
        if kind == "bidir" and policy.get("dnat") is None:
            if len(policy["src_address"]) != 1:
                raise ValueError(
                    "Для Bidirectional нужен один адресный объект источника (LLD RR.NAT.03)."
                )
            policy = {
                **policy,
                "dnat": {
                    "mode": "static",
                    "translated_address": policy["src_address"][0],
                },
            }
        rewrites = {
            side: self._resolve_rewrite(
                policy[side], side, pending_host if side == "snat" else None
            )
            for side in sorted(sides)
        }
        if kind == "bidir" and (
            any(
                rewrite.mode != "static" or rewrite.ports
                for rewrite in rewrites.values()
            )
            or normalized.src_addresses != frozenset({rewrites["dnat"].address})
        ):
            raise ValueError(
                "Условия SNAT и обратного DNAT не соответствуют Bidirectional (LLD FR.NAT.02.46)."
            )
        snat = rewrites.get("snat")
        dnat = rewrites.get("dnat")
        dnat_source = normalized.dst_addresses
        if kind == "bidir":
            assert snat is not None and snat.address is not None
            dnat_source = frozenset({snat.address})
        if (
            dnat is not None
            and dnat.ports is not None
            and (
                len(normalized.services) != 1
                or any(
                    service.proto
                    not in {SdwanServiceL4Proto.TCP, SdwanServiceL4Proto.UDP}
                    or service.port_start != service.port_end
                    for service in normalized.services
                )
            )
        ):
            raise ValueError(
                "Для замены порта DNAT нужен один порт TCP или UDP (LLD RR.NAT.06)."
            )
        sources = {"snat": normalized.src_addresses, "dnat": dnat_source}
        effects = {
            side: rewrite.effect(sources[side]) for side, rewrite in rewrites.items()
        }
        return _Rule(kind, conditions, rewrites, effects)

    def _conditions(self, policy: dict[str, Any], kind: str) -> ResolvedRuleValues:
        if any(
            policy.get(field)
            for field in ("src_interface", "dst_interface", "src_idents", "dst_idents")
        ):
            raise ValueError(
                "Мигратор не сопоставляет условия по интерфейсам или идентификаторам пользователей CSP."
            )
        endpoint = policy.get("endpoint", policy)
        if endpoint.get("endpoint_type", "zone") != "zone":
            raise ValueError("Мигратор поддерживает только NAT с условиями по зонам.")
        conditions = self._resolver.resolve_rule(
            RuleBody(
                action=SdwanRuleAction.ACCEPT,
                src_zones=self._zones(endpoint.get("src_zone"), required=True),
                dst_zones=self._zones(
                    endpoint.get("dst_zone"), required=kind != "dnat"
                ),
                src_addr_objects=self._address_ids(policy["src_address"]),
                dst_addr_objects=self._address_ids(policy["dst_address"]),
                services=policy["service"],
            )
        )
        normalized = conditions.normalized
        if not normalized.services and kind != "bidir":
            raise ValueError("Не задан сервис (LLD FR.NAT.02.06).")
        if kind == "bidir":
            if normalized.services - {ServiceValue.any()}:
                raise ValueError(
                    "Для Bidirectional нельзя ограничить сервис (LLD RR.NAT.11)."
                )
            conditions = replace(
                conditions, normalized=replace(normalized, services=frozenset())
            )

        return conditions

    @staticmethod
    def _zones(zones: dict[str, Any] | None, *, required: bool) -> list[int]:
        if zones is None and not required:
            return []
        if (
            zones is None
            or zones.get("kind") != "custom"
            or not isinstance(zones.get("zones"), list)
        ):
            raise ValueError("Мигратор не поддерживает такой формат условий по зонам.")
        ids = zones["zones"]
        if required and not ids:
            raise ValueError("Не указана обязательная зона (LLD FR.NAT.02.06).")
        if not required and ids:
            raise ValueError("Для DNAT зона назначения не применяется (LLD RR.NAT.08).")
        if any(type(zone_id) is not int for zone_id in ids):
            raise ValueError("Некорректный идентификатор зоны NAT.")
        return ids

    def _address_ids(self, refs: list[dict[str, Any]]) -> list[int]:
        ids = []
        for ref in refs:
            address_id = ref["id"]
            if self._addresses[address_id].type.value != ref["type"]:
                raise ValueError(
                    f"Тип адресного объекта №{address_id} отличается от типа в каталоге CSP."
                )
            ids.append(address_id)
        if not ids:
            raise ValueError(
                "Не задан адрес для сопоставления пакетов (LLD FR.NAT.02.06)."
            )
        return ids

    def _resolve_rewrite(
        self, rewrite: dict[str, Any], side: str, pending: IPv4Address | None
    ) -> _Rewrite:
        mode = rewrite["mode"]
        if mode not in {"static", "no_translation"} and (
            side != "snat" or mode not in {"dynamic", "in_iface", "out_iface"}
        ):
            raise ValueError(f"Мигратор не поддерживает режим трансляции «{mode}».")
        ref = rewrite.get("translated_address")
        address = None
        if ref is not None:
            address_object = self._addresses[self._address_ids([ref])[0]]
            if address_object.host is not None:
                address = AddressSpan.from_host(address_object.host)
            elif address_object.prefix is not None:
                address = AddressSpan.from_network(address_object.prefix)
            elif (
                address_object.ip_range_from is not None
                and address_object.ip_range_to is not None
            ):
                address = AddressSpan.from_range(
                    address_object.ip_range_from, address_object.ip_range_to
                )
            if address is None or (mode == "dynamic" and ref["type"] != "ip_range"):
                raise ValueError("Мигратор не может определить адрес трансляции.")
        if pending is not None:
            if mode != "dynamic" or address is not None:
                raise ValueError(
                    "Не удалось сопоставить создаваемый диапазон SNAT с режимом трансляции."
                )
            address = AddressSpan.from_host(pending)
        if (address is not None) != (mode in {"static", "dynamic"}):
            raise ValueError(
                f"Адрес трансляции не соответствует режиму {mode} (LLD FR.NAT.02.28, FR.NAT.02.34)."
            )
        ports = self._resolve_ports(rewrite.get("translated_port"), side, mode)
        return _Rewrite(mode, address, ports)

    @staticmethod
    def _resolve_ports(
        raw_ports: dict[str, Any] | None, side: str, mode: str
    ) -> tuple[int, int] | None:
        if raw_ports is None:
            return None
        first, last = raw_ports["from"], raw_ports["to"]
        if (
            type(first) is not int
            or type(last) is not int
            or not 1 <= first <= last <= 65535
        ):
            raise ValueError(
                "Некорректный диапазон портов трансляции (LLD FR.NAT.02.31, FR.NAT.02.37)."
            )
        if (side == "dnat" and (mode != "static" or first != last)) or (
            side == "snat"
            and (mode not in {"dynamic", "in_iface", "out_iface"} or first < 5700)
        ):
            raise ValueError(
                "Недопустимая замена порта (LLD FR.NAT.02.32, FR.NAT.02.38)."
            )
        return first, last

    @staticmethod
    def _overlaps(existing: _Rule, planned: _Rule) -> bool:
        return any(
            _conditions_overlap(existing.stage(side), planned.stage(side))
            for side in existing.rewrites.keys() & planned.rewrites.keys()
        )

    @staticmethod
    def _incompatible_on_overlap(existing: _Rule, planned: _Rule) -> bool:
        return any(
            existing.effects[side] != planned.effects[side]
            and _conditions_overlap(existing.stage(side), planned.stage(side))
            for side in existing.effects.keys() & planned.effects.keys()
        )


def _conditions_overlap(
    left: NormalizedRuleValues, right: NormalizedRuleValues
) -> bool:
    return (
        (
            not left.src_zones
            or not right.src_zones
            or not left.src_zones.isdisjoint(right.src_zones)
        )
        and (
            not left.dst_zones
            or not right.dst_zones
            or not left.dst_zones.isdisjoint(right.dst_zones)
        )
        and any(
            _addresses_overlap(a, b)
            for a in left.src_addresses
            for b in right.src_addresses
        )
        and any(
            _addresses_overlap(a, b)
            for a in left.dst_addresses
            for b in right.dst_addresses
        )
        and (
            not left.services
            or not right.services
            or any(
                _services_overlap(a, b) for a in left.services for b in right.services
            )
        )
    )


def _addresses_overlap(left: AddressValue, right: AddressValue) -> bool:
    if isinstance(left, AddressSpan) and isinstance(right, AddressSpan):
        return left.start <= right.end and right.start <= left.end
    # DNS can resolve to an address within either rule.
    return True


def _services_overlap(left: ServiceValue, right: ServiceValue) -> bool:
    if SdwanServiceL4Proto.ANY in (left.proto, right.proto):
        return True
    if left.proto != right.proto:
        return False
    if left.codes is not None and right.codes is not None:
        return not left.codes.isdisjoint(right.codes)
    if (
        left.port_start is not None
        and left.port_end is not None
        and right.port_start is not None
        and right.port_end is not None
    ):
        return left.port_start <= right.port_end and right.port_start <= left.port_end
    return True
