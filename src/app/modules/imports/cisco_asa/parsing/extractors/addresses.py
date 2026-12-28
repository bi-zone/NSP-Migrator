from __future__ import annotations

from dataclasses import dataclass

from app.modules.imports.cisco_asa.domain.parsed_config import (
    ParsedAddressObject,
    ParsedObjectType,
)
from app.modules.imports.cisco_asa.parsing.index import AsaIndex
from app.modules.imports.cisco_asa.parsing.tree import ConfigTree


@dataclass(slots=True)
class AddressExtractionResult:
    """Address objects extracted from indexed object network / group headers."""

    address_objects: list[ParsedAddressObject]


def _subnet_payload(parts: list[str]) -> dict:
    if len(parts) >= 3:
        return {"type": "subnet", "ip": parts[1], "mask": parts[2]}
    if len(parts) == 2 and "/" in parts[1]:
        ip, mask = parts[1].split("/", 1)
        return {"type": "subnet", "ip": ip, "mask": mask}
    return {}


def _parse_object_network_children(children: list[str]) -> dict:
    """Parse indented body lines under object network NAME.

    Produces payload dicts consumed by _addr_object_from_payload during
    normalizer header materialization. Recognized types: host, subnet,
    range, fqdn. Unrecognized lines (including object-level NAT) accumulate
    in raw_lines and must not be treated as a new address object.
    """
    payload: dict = {}
    for line in children:
        low = line.lower()
        if low.startswith("host "):
            payload["type"] = "host"
            payload["ip"] = line.split(maxsplit=1)[1].strip()
        elif low.startswith("subnet "):
            payload.update(_subnet_payload(line.split()))
        elif low.startswith("range "):
            parts = line.split()
            if len(parts) >= 3:
                payload["type"] = "range"
                payload["start"] = parts[1]
                payload["end"] = parts[2]
        elif low.startswith("fqdn "):
            parts = line.split()
            payload["type"] = "fqdn"
            payload["name"] = parts[-1]
            if len(parts) == 3 and parts[1].lower() in {"v4", "v6"}:
                payload["ip_version"] = int(parts[1][1])
        elif low.startswith("description "):
            payload["description"] = line.split(maxsplit=1)[1].strip()
        else:
            payload.setdefault("raw_lines", []).append(line)
    return payload


def _merge_object_network_declarations(
    declarations: list[tuple[int, dict]],
) -> tuple[int, dict]:
    """Merge reopened object network stanzas that share one ASA name.

    Cisco ASA may reopen ``object network NAME`` in a later stanza to attach
    object-level NAT. That second header is not a new object: it has no
    host/subnet/range/fqdn body, so treating it as last-wins replaces a
    typed address with an empty payload and the normalizer emits
    UNRESOLVED_ADDR under the same name.

    Merge rules:
    - address ``type`` and value fields come from the last typed stanza;
    - ``description`` is the last non-empty description across stanzas;
    - ``raw_lines`` (typically NAT) are concatenated from every stanza and
      never become ``type``;
    - source node is the typed stanza so trace points at the address
      definition; if no stanza is typed, fall back to the last header.
    """
    typed = [
        declaration
        for declaration in declarations
        if declaration[1].get("type") is not None
    ]
    node_idx, base_payload = typed[-1] if typed else declarations[-1]

    merged = {
        key: value
        for key, value in base_payload.items()
        if key not in {"description", "raw_lines"}
    }

    descriptions = [
        payload["description"]
        for _, payload in declarations
        if payload.get("description")
    ]
    if descriptions:
        merged["description"] = descriptions[-1]

    raw_lines = [
        line for _, payload in declarations for line in payload.get("raw_lines") or []
    ]
    if raw_lines:
        merged["raw_lines"] = raw_lines

    return node_idx, merged


def _parse_object_group_network_children(children: list[str]) -> dict:
    """Parse indented body lines under object-group network NAME.

    Member lines become dict entries in payload["members"]. Order of
    if branches matters: network-object object must precede the generic
    network-object subnet branch (see forensic notes in project docs).

    String ref normalization is deferred to normalize_address_group_members.
    """
    payload: dict = {"members": []}
    for line in children:
        low = line.lower()
        if low.startswith("network-object host "):
            ip = line.split(maxsplit=2)[2].strip()
            payload["members"].append({"type": "host", "ip": ip})
        elif low.startswith("network-object object "):
            name = line.split(maxsplit=2)[2].strip()
            payload["members"].append({"type": "object", "name": name})
        elif low.startswith("network-object "):
            member = _subnet_payload(line.split())
            if member:
                payload["members"].append(member)
            else:
                payload.setdefault("raw_lines", []).append(line)
        elif low.startswith("group-object "):
            name = line.split(maxsplit=1)[1].strip()
            payload["members"].append({"type": "group", "name": name})
        elif low.startswith("description "):
            payload["description"] = line.split(maxsplit=1)[1].strip()
        else:
            payload.setdefault("raw_lines", []).append(line)
    return payload


def _resolve_aliases(payload: dict, aliases: dict[str, str]) -> None:
    for key in ("ip", "start", "end"):
        if key in payload:
            payload[key] = aliases.get(payload[key], payload[key])
    for member in payload.get("members", ()):
        _resolve_aliases(member, aliases)


class AddressExtractor:
    """Extract address objects and network groups from config tree + index."""

    def extract(self, tree: ConfigTree, index: AsaIndex) -> AddressExtractionResult:
        """Build ParsedAddressObject list from indexed object headers.

        Uses AsaIndex.object_network and object_group_network to locate
        header nodes, then reads indented children via tree.children.

        Args:
            tree: Parsed configuration tree.
            index: Name->node index from AsaIndex.from_tree.

        Returns:
            Combined leaf objects and address groups with source_line set
            to the header line number (used for trace in normalizer).
        """
        results: list[ParsedAddressObject] = []

        for name, node_indices in index.object_network.items():
            declarations = [
                (
                    node_idx,
                    _parse_object_network_children(
                        [c.line.stripped for c in tree.children(node_idx)]
                    ),
                )
                for node_idx in node_indices
            ]
            node_idx, payload = _merge_object_network_declarations(declarations)
            source_span = tree.source_span(node_idx)
            results.append(
                ParsedAddressObject(
                    name=name,
                    kind=ParsedObjectType.ADDRESS,
                    payload=payload,
                    source_line=source_span.line_start,
                    source_line_end=source_span.line_end,
                    source_fragment=source_span.fragment,
                )
            )

        for name, node_idx in index.object_group_network.items():
            source_span = tree.source_span(node_idx)
            children = [c.line.stripped for c in tree.children(node_idx)]
            results.append(
                ParsedAddressObject(
                    name=name,
                    kind=ParsedObjectType.ADDRESS_GROUP,
                    payload=_parse_object_group_network_children(children),
                    source_line=source_span.line_start,
                    source_line_end=source_span.line_end,
                    source_fragment=source_span.fragment,
                )
            )

        for item in results:
            _resolve_aliases(item.payload, index.address_aliases)
        return AddressExtractionResult(address_objects=results)
