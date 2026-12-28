"""Resolve the directional service tuples used by ASA NAT."""

from dataclasses import dataclass, replace

from app.modules.imports.cisco_asa.domain.parsed_config import (
    ParsedObjectType,
    ParsedServiceObject,
)
from app.modules.imports.cisco_asa.domain.parsed_nat import AsaNatRule
from app.modules.imports.cisco_asa.parsing.service_catalog import parse_port_token

PortRanges = tuple[tuple[int, int], ...]
_ANY: PortRanges = ((0, 65535),)
_PROTOCOLS = {"tcp": (6,), "udp": (17,), "tcp-udp": (6, 17), "sctp": (132,)}


@dataclass(frozen=True, slots=True)
class NatService:
    protocols: tuple[int, ...] = ()
    source: PortRanges = _ANY
    destination: PortRanges = _ANY


def _port(token: str) -> int:
    value = parse_port_token(token)
    if value is None or not 0 <= value <= 65535:
        raise ValueError(f"unresolved NAT service port {token}")
    return value


def _ranges(operator: str, tokens: list[str]) -> PortRanges:
    lo = _port(tokens[0])
    if operator == "range":
        hi = _port(tokens[1])
        if lo > hi:
            raise ValueError("inverted NAT service port range")
        return ((lo, hi),)
    if operator == "eq":
        return ((lo, lo),)
    candidates = {
        "lt": ((0, lo - 1),),
        "gt": ((lo + 1, 65535),),
        "neq": ((0, lo - 1), (lo + 1, 65535)),
    }
    if operator not in candidates:
        raise ValueError(f"unknown NAT port operator {operator}")
    result = tuple(item for item in candidates[operator] if item[0] <= item[1])
    if not result:
        raise ValueError("empty NAT service port range")
    return result


def _named(name: str, services: dict[str, ParsedServiceObject]) -> NatService:
    if name.lower() == "any":
        return NatService()
    obj = services.get(name)
    if obj is None:
        raise ValueError(f"unresolved NAT service {name}")
    # Source text retains both port roles and any syntax discarded by the ACL materializer.
    bodies = [
        line.split()[1:]
        for line in obj.source_fragment.splitlines()
        if line.strip().lower().startswith("service ")
    ]
    if len(bodies) != 1 or not bodies[0]:
        raise ValueError(f"invalid NAT service {name}")
    protocol, *words = bodies[0]
    if protocol.lower() not in _PROTOCOLS:
        raise ValueError(f"unsupported NAT service protocol {protocol}")
    bounds: dict[str, PortRanges] = {}
    while words:
        if len(words) < 3:
            raise ValueError(f"incomplete NAT service {name}")
        role, operator = words[0].lower(), words[1].lower()
        count = 4 if operator == "range" else 3
        if (
            role not in {"source", "destination"}
            or role in bounds
            or len(words) < count
        ):
            raise ValueError(f"invalid NAT service clause in {name}")
        bounds[role] = _ranges(operator, words[2:count])
        words = words[count:]
    return NatService(
        _PROTOCOLS[protocol.lower()],
        bounds.get("source", _ANY),
        bounds.get("destination", _ANY),
    )


def nat_services(
    rule: AsaNatRule, parsed_services: list[ParsedServiceObject]
) -> tuple[NatService, NatService]:
    if not rule.service:
        return NatService(), NatService()
    if rule.owner is not None:
        proto, real, mapped = rule.service
        if proto.lower() not in _PROTOCOLS:
            raise ValueError(f"unknown Object NAT service protocol {proto}")
        protocols = _PROTOCOLS[proto.lower()]
        return NatService(protocols, _ranges("eq", [real])), NatService(
            protocols, _ranges("eq", [mapped])
        )
    services = {
        item.name: item
        for item in parsed_services
        if item.kind == ParsedObjectType.SERVICE
    }
    before, after = (_named(name, services) for name in rule.service)
    if before.protocols and after.protocols and before.protocols != after.protocols:
        raise ValueError("NAT service protocols differ between input and output")
    if rule.mode == "dynamic":
        before = replace(before, source=_ANY)
        after = replace(after, source=_ANY)
    return before, after


def port_mapping(
    before: PortRanges, after: PortRanges
) -> tuple[int | None, int | None]:
    if before == after or after == _ANY:
        return None, None
    if len(after) == 1 and after[0][0] == after[0][1]:
        return after[0][0], None
    offset = after[0][0] - before[0][0]
    if tuple((low + offset, high + offset) for low, high in before) == after:
        return None, offset
    raise ValueError("NAT service ranges do not have a single port offset")
