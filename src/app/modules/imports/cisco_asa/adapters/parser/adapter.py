from __future__ import annotations

import re

from app.modules.imports.cisco_asa.domain.parsed_config import ParsedConfig
from app.modules.imports.cisco_asa.domain.parsed_nat import AsaNatSource
from app.modules.imports.cisco_asa.parsing.address_group_members import (
    normalize_address_group_members,
)
from app.modules.imports.cisco_asa.parsing.extractors.acls import ExtendedAclExtractor
from app.modules.imports.cisco_asa.parsing.extractors.addresses import AddressExtractor
from app.modules.imports.cisco_asa.parsing.extractors.nat import (
    extract_interfaces,
    extract_nat,
)
from app.modules.imports.cisco_asa.parsing.extractors.protocol_groups import (
    ProtocolGroupExtractor,
)
from app.modules.imports.cisco_asa.parsing.extractors.services import ServiceExtractor
from app.modules.imports.cisco_asa.parsing.extractors.usage import AclUsageClassifier
from app.modules.imports.cisco_asa.parsing.extractors.zones import ZoneResolver
from app.modules.imports.cisco_asa.parsing.index import AsaIndex
from app.modules.imports.cisco_asa.parsing.tree import ConfigTreeBuilder
from app.modules.imports.errors import DomainValidationError


def _setting_source(raw: str, match: re.Match[str]) -> AsaNatSource:
    return AsaNatSource(
        raw.count("\n", 0, match.start()) + 1,
        match.group().splitlines()[0],
    )


def _pat_block_setting(
    raw: str, setting: str, default: int, sources: dict[str, AsaNatSource]
) -> int:
    value = re.search(rf"^xlate block-allocation {setting} (\d+)\s*$", raw, re.M | re.I)
    if value is None:
        return default
    sources[setting] = _setting_source(raw, value)
    return int(value[1])


class CiscoAsaParserAdapter:
    """Adapter that parses raw ASA text into internal parsed config model."""

    def parse(self, raw_text: str) -> ParsedConfig:
        """Parse raw Cisco ASA configuration text into ParsedConfig structure.

        Args:
            raw_text: Raw uploaded configuration text.

        Returns:
            Parsed Cisco ASA configuration model ready for normalization.
        """
        if not raw_text.strip():
            raise DomainValidationError("Cisco ASA config is empty")

        tree = ConfigTreeBuilder().build(raw_text)
        index = AsaIndex.from_tree(tree)
        zones = ZoneResolver.from_tree(tree, index)
        usage = AclUsageClassifier.from_tree(tree, index)

        addresses = AddressExtractor().extract(tree, index)
        services = ServiceExtractor().extract(tree, index)
        protocol_groups = ProtocolGroupExtractor().extract(tree, index)
        acls = ExtendedAclExtractor().extract(tree, zones=zones, usage=usage)

        version = re.search(
            r"^ASA Version (\d+)\.(\d+)(?:\((\d+)\))?", raw_text, re.I | re.M
        )
        settings = (
            {"asa_version": _setting_source(raw_text, version)} if version else {}
        )
        transparent = next(
            (
                node.line
                for node in tree.nodes
                if node.line.stripped.lower() == "firewall transparent"
            ),
            None,
        )
        if transparent is not None:
            settings["transparent"] = AsaNatSource(
                transparent.line_no, transparent.text
            )
        aliases = {}
        for node in tree.nodes:
            fields = node.line.stripped.split(maxsplit=3)
            if (
                node.parent_idx is None
                and len(fields) >= 3
                and fields[0].lower() == "name"
            ):
                aliases[fields[2]] = AsaNatSource(node.line.line_no, node.line.text)
        parsed = ParsedConfig(
            pat_block_size=_pat_block_setting(raw_text, "size", 512, settings),
            pat_max_blocks_per_host=_pat_block_setting(
                raw_text, "maximum-per-host", 4, settings
            ),
            asa_version=tuple(int(part) for part in version.groups() if part)
            if version
            else None,
            transparent=transparent is not None,
            nat_settings=settings,
            nat_aliases=aliases,
            nat_rules=extract_nat(tree, index.address_aliases),
            interfaces=extract_interfaces(tree),
            address_objects=addresses.address_objects,
            service_objects=[*services.services, *protocol_groups.protocol_groups],
            rules=acls.rules,
            crypto_map_links=[
                link for links in index.crypto_map_by_acl.values() for link in links
            ],
        )
        normalize_address_group_members(parsed)

        if not (parsed.rules or parsed.nat_rules or parsed.asa_version):
            raise DomainValidationError("No ACL rules found in Cisco ASA config")
        return parsed
