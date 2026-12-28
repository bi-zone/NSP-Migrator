"""Extract ASA user NAT commands without interpreting ACLs."""

import re
from collections import deque
from dataclasses import replace
from ipaddress import ip_interface
from typing import Literal, cast

from app.modules.imports.cisco_asa.domain.parsed_nat import (
    AsaInterface,
    AsaNatAddress,
    AsaNatRule,
    AsaNatSource,
)
from app.modules.imports.cisco_asa.parsing.tree import ConfigNode, ConfigTree

_INTERFACE_PAIR = re.compile(r"^\(\s*([^,()\s]+)\s*,\s*([^,()\s]+)\s*\)\s*")
_LEGACY = re.compile(r"^nat\s+\(\s*[^,()]+\s*\)\s+\d+\b", re.I)
_PAT_OPTIONS = {
    "round-robin",
    "extended",
    "flat",
    "include-reserve",
    "block-allocation",
}
_RULE_OPTIONS = {
    "dns",
    "net-to-net",
    "no-proxy-arp",
    "route-lookup",
    "inactive",
    "unidirectional",
}


class _NatTokens(deque[str]):
    def __init__(self, text: str, rule: AsaNatRule, offset: int) -> None:
        self.spans = list(re.finditer(r"\S+", text))
        self.text = text
        self.rule = rule
        self.offset = offset
        super().__init__(span.group() for span in self.spans)

    @property
    def position(self) -> int:
        return len(self.spans) - len(self)

    def capture(self, role: str, start: int) -> None:
        if start < self.position:
            lo = self.spans[start].start() + self.offset
            hi = self.spans[self.position - 1].end() + self.offset
            self.rule.fragments[role] = AsaNatSource(
                self.rule.line, self.rule.text[lo:hi]
            )

    def take(self, role: str) -> str:
        start = self.position
        value = _take(self)
        self.capture(role, start)
        return value


def _take(tokens: deque[str]) -> str:
    if not tokens:
        raise ValueError("incomplete NAT command")
    return tokens.popleft()


def _peek(tokens: deque[str]) -> str:
    return tokens[0].lower() if tokens else ""


def _expect(tokens: deque[str], word: str) -> None:
    if _take(tokens).lower() != word:
        raise ValueError(f"expected {word}")


def _address(tokens: _NatTokens, role: str) -> AsaNatAddress:
    start = tokens.position
    value = _take(tokens)
    keyword = value.lower()
    if keyword == "interface":
        ipv6 = _peek(tokens) == "ipv6"
        if ipv6:
            tokens.popleft()
        tokens.capture(role, start)
        return AsaNatAddress("interface", 6 if ipv6 else 4)
    tokens.capture(role, start)
    return AsaNatAddress("any" if keyword == "any" else value)


def _header(rule: AsaNatRule, offset: int) -> tuple[AsaNatRule, _NatTokens]:
    body = rule.text[offset:]
    pair = _INTERFACE_PAIR.match(body)
    if pair:
        ingress, egress = (
            None if name.lower() == "any" else name for name in pair.groups()
        )
        rule = replace(rule, ingress=ingress, egress=egress)
        for role, value in zip(("ingress", "egress"), pair.groups(), strict=True):
            rule.fragments[role] = AsaNatSource(rule.line, value)
        body = body[pair.end() :]
        offset += pair.end()
    tokens = _NatTokens(body, rule, offset)
    if rule.owner is None:
        if _peek(tokens) == "after-auto":
            tokens.take("section")
            rule = replace(rule, section=3)
        if _peek(tokens).isdigit():
            rule = replace(rule, sequence=int(tokens.take("sequence")))
    return rule, tokens


def _source(rule: AsaNatRule, tokens: _NatTokens) -> AsaNatRule:
    if rule.owner is None:
        _expect(tokens, "source")
    mode = tokens.take("source_mode").lower()
    if mode not in ("static", "dynamic"):
        raise ValueError(f"unknown NAT source type {mode}")
    source = (
        _address(tokens, "real_source")
        if rule.owner is None
        else AsaNatAddress(rule.owner)
    )
    mapped_source = None
    pool = None
    fallback = None
    options: set[str] = set()
    deterministic_size = None
    deterministic_algorithm = None
    if _peek(tokens) != "pat-pool":
        mapped_source = _address(tokens, "mapped_source")
    if mode == "dynamic" and _peek(tokens) == "pat-pool":
        tokens.popleft()
        pool = _address(tokens, "pat_pool")
        while _peek(tokens) in _PAT_OPTIONS:
            options.add(tokens.take(_peek(tokens)).lower())
        if "block-allocation" in options and _peek(tokens) == "deterministic":
            start = tokens.position
            tokens.popleft()
            deterministic_size = int(_take(tokens))
            deterministic_algorithm = _take(tokens).lower()
            tokens.capture("deterministic", start)
            if not 32 <= deterministic_size <= 32256 or deterministic_algorithm not in {
                "sequential",
                "inverse",
                "block-to-net",
            }:
                raise ValueError("invalid deterministic ASA PAT configuration")
    if mode == "dynamic" and _peek(tokens) == "interface":
        fallback = _address(tokens, "interface_fallback")
    return replace(
        rule,
        mode=cast(Literal["static", "dynamic"], mode),
        source=source,
        mapped_source=mapped_source,
        pat_pool=pool,
        interface_fallback=fallback,
        deterministic_pat_size=deterministic_size,
        deterministic_pat_algorithm=deterministic_algorithm,
        options=frozenset(options),
    )


def _tail(rule: AsaNatRule, tokens: _NatTokens) -> AsaNatRule:
    if _peek(tokens) == "destination" and rule.owner is None:
        tokens.popleft()
        _expect(tokens, "static")
        destination = _address(tokens, "mapped_destination")
        mapped_destination = _address(tokens, "real_destination")
        rule = replace(
            rule, destination=destination, mapped_destination=mapped_destination
        )
    if _peek(tokens) == "service":
        tokens.popleft()
        fields = (
            ("protocol", "service_before", "service_after")
            if rule.owner
            else ("service_before", "service_after")
        )
        rule = replace(rule, service=tuple(tokens.take(role) for role in fields))
    options = set(rule.options)
    description = None
    while tokens:
        option = tokens.take(_peek(tokens)).lower()
        if option == "description":
            spans = list(re.finditer(r"\S+", rule.text))
            description = rule.text[spans[-len(tokens)].start() :] if tokens else ""
            if tokens:
                rule.fragments["description"] = AsaNatSource(rule.line, description)
            break
        if option not in _RULE_OPTIONS or option in options:
            raise ValueError(f"unexpected NAT option {option}")
        options.add(option)
    return replace(rule, options=frozenset(options), description=description)


def _line_source(node: ConfigNode) -> AsaNatSource:
    return AsaNatSource(node.line.line_no, node.line.text)


def extract_nat(tree: ConfigTree, aliases: dict[str, str]) -> list[AsaNatRule]:
    rules = []
    for node in tree.nodes:
        header = re.match(r"\s*(\S+)\s*", node.line.text)
        assert header is not None
        command = header[1]
        if command.lower() not in {"nat", "static", "global"}:
            continue
        owner = None
        if node.parent_idx is not None:
            parent_node = tree.nodes[node.parent_idx]
            parent = parent_node.line.stripped.split(maxsplit=2)
            if len(parent) != 3 or [word.lower() for word in parent[:2]] != [
                "object",
                "network",
            ]:
                continue
            owner = parent[2]
        rule = AsaNatRule(
            section=2 if owner else 1,
            line=node.line.line_no,
            text=node.line.text,
            owner=owner,
        )
        if owner is not None:
            rule.fragments["real_source"] = _line_source(parent_node)
        if command.lower() != "nat" or _LEGACY.match(node.line.stripped):
            if owner is None:
                rules.append(replace(rule, section=0, error="legacy NAT syntax"))
            continue
        try:
            rule, tokens = _header(rule, header.end())
            rule = _source(rule, tokens)
            rule = _tail(rule, tokens)
            if (
                rule.owner
                and rule.mapped_source
                and rule.mapped_source.value in aliases
            ):
                rule = replace(
                    rule, mapped_source=AsaNatAddress(aliases[rule.mapped_source.value])
                )
        except ValueError as exc:
            rule = replace(rule, error=str(exc))
        rules.append(rule)
    return rules


def _interface_address(tokens: list[str]) -> str | None:
    if len(tokens) < 3 or tokens[1].lower() != "address":
        return None
    family, address = tokens[0].lower(), tokens[2]
    if family == "ip" and address.lower() not in {"dhcp", "pppoe"}:
        if len(tokens) < 4:
            raise ValueError("missing interface netmask")
        return str(ip_interface(f"{address}/{tokens[3]}"))
    if (
        family == "ipv6"
        and ("/" in address or ":" in address)
        and "eui-64" not in tokens[3:]
    ):
        return str(ip_interface(address))
    return None


def extract_interfaces(tree: ConfigTree) -> list[AsaInterface]:
    interfaces = []
    for node in tree.nodes:
        header = node.line.stripped.split()
        if (
            node.parent_idx is not None
            or len(header) != 2
            or header[0].lower() != "interface"
        ):
            continue
        hardware = name = header[1]
        addresses = []
        errors = []
        sources = [_line_source(node)]
        bridge_group = None
        for child in tree.children(node.idx):
            tokens = child.line.stripped.split()
            match tokens[0].lower(), tokens[1:]:
                case "nameif", [label]:
                    name = label
                    sources.append(_line_source(child))
                case "bridge-group", [group] if group.isdigit():
                    bridge_group = int(group)
                    sources.append(_line_source(child))
                case _:
                    try:
                        address = _interface_address(tokens)
                    except ValueError:
                        errors.append(child.line.text)
                        sources.append(_line_source(child))
                        continue
                    if address is not None:
                        addresses.append(address)
                        sources.append(_line_source(child))
        interfaces.append(
            AsaInterface(
                name,
                hardware,
                tuple(addresses),
                bridge_group,
                tuple(errors),
                tuple(sources),
            )
        )
    return interfaces
