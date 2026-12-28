"""Regression cases for extracting and normalizing ASA NAT."""

from pathlib import Path
from uuid import uuid4

import pytest

from app.modules.canonical.domain.enums import NatCoverageStatus
from app.modules.canonical.nat.domain import enums as nat
from app.modules.imports.cisco_asa.adapters.normalizer import CiscoAsaNormalizerAdapter
from app.modules.imports.cisco_asa.adapters.parser import CiscoAsaParserAdapter
from app.modules.trace.domain.enums import TraceCanonicalKind

SAMPLE = Path(__file__).resolve().parents[6] / "docs/samples/cisco-asa-nat.cfg"


def _normalize(raw: str):
    parsed = CiscoAsaParserAdapter().parse(raw)
    return parsed, CiscoAsaNormalizerAdapter().normalize(
        parsed, source_snapshot_id=uuid4()
    )


def test_sample_preserves_fw_and_all_nat_sections():
    parsed, result = _normalize(SAMPLE.read_text())
    graph = result.canonical.nat
    assert graph.coverage_status == NatCoverageStatus.COMPLETE, result.canonical.issues
    assert [
        sum(item.section == section for item in parsed.nat_rules)
        for section in (1, 2, 3)
    ] == [4, 5, 2]
    assert len(parsed.rules) == len(result.canonical.rules) == 1
    assert len(graph.rules) == 15
    auto = graph.stages[1]
    assert auto.rule_evaluation == nat.NatRuleEvaluation.INDEPENDENT_SIDES
    assert auto.egress_basis == nat.NatEgressBasis.CURRENT_ROUTE
    auto_set = next(item for item in graph.rule_sets if item.stage_id == auto.id)
    assert [
        item.name
        for item in graph.rules
        if item.rule_set_id == auto_set.id and item.reverse_of_rule_id is None
    ] == ["BYPASS", "DMZ_WEB", "LAN_V6", "LAN_DYN_RANGE", "WAN_MONITORS"]
    web = next(
        item
        for item in graph.rules
        if item.name == "DMZ_WEB" and item.reverse_of_rule_id is None
    )
    reverse = next(item for item in graph.rules if item.reverse_of_rule_id == web.id)
    assert web.match_side == nat.NatTranslationSide.SOURCE
    assert reverse.match_side == nat.NatTranslationSide.DESTINATION
    assert reverse.egress_mode == nat.NatEgressMode.OVERRIDE
    assert (
        next(row for row in graph.translations if row.rule_id == reverse.id).fixed_port
        == 443
    )
    object_id = next(
        item.id
        for item in result.canonical.objects
        if item.object_key == "addr:DMZ_WEB"
    )
    assert any(op.target_object_id == object_id for op in result.canonical.operands)
    assert any(
        op.rule_id == web.id and op.target_object_id == object_id
        for op in graph.operands
    )
    jitsi = next(
        item
        for item in graph.rules
        if item.description == "Interface PAT and port DNAT"
    )
    jitsi_rows = [row for row in graph.translations if row.rule_id == jitsi.id]
    assert [(row.side, row.port_mode, row.fixed_port) for row in jitsi_rows] == [
        (nat.NatTranslationSide.SOURCE, nat.NatPortMode.ALLOCATE, None),
        (nat.NatTranslationSide.DESTINATION, nat.NatPortMode.FIXED, 10000),
    ]
    fallback = next(item for item in graph.rules if item.name == "LAN_DYN_RANGE")
    assert [
        (row.trigger, row.port_mode)
        for row in graph.translations
        if row.rule_id == fallback.id
    ] == [
        (nat.NatTranslationTrigger.ALWAYS, nat.NatPortMode.PRESERVE),
        (nat.NatTranslationTrigger.POOL_EXHAUSTED, nat.NatPortMode.ALLOCATE),
    ]
    assert (
        next(row for row in graph.translations if row.pat_round_robin).port_mode
        == nat.NatPortMode.ALLOCATE
    )
    trace = [
        row
        for row in result.trace.records
        if row.canonical_kind == TraceCanonicalKind.NAT_RULE
        and row.canonical_role in {"forward", "reverse"}
    ]
    assert len(trace) == len(graph.rules)
    assert all(
        row.source_fragment
        == SAMPLE.read_text().splitlines()[row.source_line_start - 1]
        for row in trace
    )
    evidence = result.trace.records
    reverse_match = next(
        row
        for row in graph.operands
        if row.rule_id == reverse.id and row.role == nat.NatOperandRole.DST_PORT
    )
    assert any(
        row.canonical_kind == TraceCanonicalKind.NAT_RULE_OPERAND
        and row.canonical_id == reverse_match.id
        and row.source_fragment == "8443"
        for row in evidence
    )
    forward_match = next(
        row
        for row in graph.operands
        if row.rule_id == web.id and row.role == nat.NatOperandRole.SRC_OBJECT
    )
    assert any(
        row.canonical_id == forward_match.id
        and row.source_fragment == "object network DMZ_WEB"
        and row.source_line_start
        == next(item.line for item in parsed.nat_rules if item.owner == "DMZ_WEB") - 1
        for row in evidence
    )
    assert any(
        row.canonical_kind == TraceCanonicalKind.NAT_TRANSLATION
        and row.canonical_id == jitsi_rows[1].id
        and row.canonical_role == "service_after"
        and row.source_fragment == "JITSI_REAL"
        for row in evidence
    )
    fallback_translation = next(
        row
        for row in graph.translations
        if row.rule_id == fallback.id
        and row.trigger == nat.NatTranslationTrigger.POOL_EXHAUSTED
    )
    assert any(
        row.canonical_id == fallback_translation.id
        and row.canonical_role == "interface_fallback"
        and row.source_fragment == "interface"
        for row in evidence
    )


@pytest.mark.parametrize(
    ("config", "coverage", "rules"),
    [
        ("ASA Version 9.18(4)\n", NatCoverageStatus.COMPLETE, 0),
        (
            "nat (inside,outside) source dynamic any interface",
            NatCoverageStatus.COMPLETE,
            1,
        ),
        (
            "nat (inside,outside) source dynamic MISSING interface",
            NatCoverageStatus.PARTIAL,
            1,
        ),
        (
            "nat (inside,outside) after-auto source dynamic any pat-pool",
            NatCoverageStatus.PARTIAL,
            1,
        ),
        (
            "nat (inside) 0 access-list NO_NAT\nglobal (outside) 1 interface",
            NatCoverageStatus.UNSUPPORTED,
            0,
        ),
        (
            "ASA Version 9.18(4)\nvpn load-balancing\n nat 192.0.2.42",
            NatCoverageStatus.COMPLETE,
            0,
        ),
    ],
)
def test_nat_without_acl_and_diagnostics(config, coverage, rules):
    _, result = _normalize(config)
    graph = result.canonical.nat
    assert result.canonical.rules == []
    assert graph.coverage_status == coverage
    assert len(graph.rules) == rules
    if coverage != NatCoverageStatus.COMPLETE:
        assert result.canonical.issues[0].source_line_start == 1


def test_net_to_net_and_static_port_ranges_in_both_directions():
    _, result = _normalize("""
ASA Version 9.18(4)
object network REAL
 subnet 10.0.0.0 255.255.255.0
object network MAPPED
 subnet 2001:db8:20::/120
object service REAL_SVC
 service tcp source range 8000 8009
object service MAPPED_SVC
 service tcp source range 9000 9009
nat (inside,outside) source static REAL MAPPED service REAL_SVC MAPPED_SVC net-to-net
""")
    graph = result.canonical.nat
    assert graph.coverage_status == NatCoverageStatus.COMPLETE
    assert [
        (row.side, row.static_mapping, row.port_offset) for row in graph.translations
    ] == [
        (nat.NatTranslationSide.SOURCE, nat.NatStaticMapping.REAL_TO_MAPPED, 1000),
        (
            nat.NatTranslationSide.DESTINATION,
            nat.NatStaticMapping.MAPPED_TO_REAL,
            -1000,
        ),
    ]


def test_pat_block_allocation_preserves_global_parameters():
    _, result = _normalize("""
ASA Version 9.18(4)
xlate block-allocation size 1024
xlate block-allocation maximum-per-host 8
object network POOL
 range 198.51.100.40 198.51.100.49
nat (inside,outside) source dynamic any pat-pool POOL round-robin block-allocation
""")
    graph = result.canonical.nat
    assert graph.coverage_status == NatCoverageStatus.COMPLETE
    assert len(graph.translations) == 1
    translation = graph.translations[0]
    assert translation.pat_round_robin and translation.pat_block_allocation
    assert (translation.pat_block_size, translation.pat_max_blocks_per_host) == (
        1024,
        8,
    )
    assert (translation.allocate_port_from, translation.allocate_port_to) == (
        1024,
        65535,
    )
    assert {
        (row.source_line_start, row.source_fragment)
        for row in result.trace.records
        if row.canonical_id == translation.id and row.canonical_role == "pat_setting"
    } == {
        (3, "xlate block-allocation size 1024"),
        (4, "xlate block-allocation maximum-per-host 8"),
    }


def test_mixed_dynamic_pool_and_interface_fallback():
    _, result = _normalize("""
ASA Version 9.18(4)
object network RANGE
 range 198.51.100.40 198.51.100.49
object-group network POOL
 network-object host 198.51.100.55
 network-object object RANGE
nat (inside,outside) source dynamic any POOL interface
""")
    graph = result.canonical.nat
    assert graph.coverage_status == NatCoverageStatus.COMPLETE, result.canonical.issues
    assert [
        (row.address_source, row.port_mode, row.trigger) for row in graph.translations
    ] == [
        (
            nat.NatAddressSource.POOL,
            nat.NatPortMode.PRESERVE,
            nat.NatTranslationTrigger.ALWAYS,
        ),
        (
            nat.NatAddressSource.OBJECT,
            nat.NatPortMode.ALLOCATE,
            nat.NatTranslationTrigger.POOL_EXHAUSTED,
        ),
        (
            nat.NatAddressSource.INTERFACE,
            nat.NatPortMode.ALLOCATE,
            nat.NatTranslationTrigger.POOL_EXHAUSTED,
        ),
    ]


def test_nat64_dnat_uses_embedded_mapping_and_preserves_origin_family():
    _, result = _normalize("""
ASA Version 9.18(4)
object network REAL_V6
 subnet 2001:db8::/64
object network MAPPED_V6
 subnet 2001:db8:64::/96
object network REAL_V4
 subnet 0.0.0.0 0.0.0.0
nat (inside,outside) source dynamic REAL_V6 interface destination static MAPPED_V6 REAL_V4
""")
    graph = result.canonical.nat
    assert graph.coverage_status == NatCoverageStatus.COMPLETE, result.canonical.issues
    assert graph.translations[0].interface_ip_version == 4
    assert graph.translations[1].static_mapping == nat.NatStaticMapping.EXTRACT_IPV4
    assert (
        next(
            op for op in graph.operands if op.role == nat.NatOperandRole.IP_VERSION
        ).ip_version
        == 6
    )


def test_twice_nat_preserves_fqdn_destination_and_ignores_source_port_for_dynamic():
    _, result = _normalize("""
ASA Version 9.18(4)
object network EXTERNAL_NAME
 fqdn v4 service.example.net
object network SERVER
 host 203.0.113.11
object service PUBLIC
 service tcp source eq 2000 destination eq 8443
object service REAL
 service tcp source eq 3000 destination eq 443
nat (inside,outside) source dynamic any interface destination static EXTERNAL_NAME SERVER service PUBLIC REAL
""")
    graph = result.canonical.nat
    assert graph.coverage_status == NatCoverageStatus.COMPLETE, result.canonical.issues
    obj = next(
        item for item in result.canonical.objects if item.fqdn == "service.example.net"
    )
    assert obj.ip_version == 4
    assert any(
        op.role == nat.NatOperandRole.DST_OBJECT and op.target_object_id == obj.id
        for op in graph.operands
    )
    assert not any(op.role == nat.NatOperandRole.SRC_PORT for op in graph.operands)
    assert (
        next(
            row
            for row in graph.translations
            if row.side == nat.NatTranslationSide.DESTINATION
        ).fixed_port
        == 443
    )


def test_deterministic_pat_preserves_per_rule_algorithm_and_size():
    _, result = _normalize("""
ASA Version 9.24(10)
object network SUBSCRIBERS
 subnet 10.0.0.0 255.255.255.0
object network POOL
 range 198.51.100.0 198.51.100.12
nat (inside,outside) source dynamic SUBSCRIBERS pat-pool POOL block-allocation deterministic 2048 inverse
""")
    graph = result.canonical.nat
    assert graph.coverage_status == NatCoverageStatus.COMPLETE, result.canonical.issues
    row = graph.translations[0]
    assert row.pat_block_assignment == nat.NatPatBlockAssignment.INVERSE
    assert row.pat_block_size == 2048
    assert row.pat_max_blocks_per_host == 1


def test_object_nat_resolves_asa_aliases_and_keeps_exact_source_line():
    parsed, result = _normalize("""
names
name 10.0.0.5 INSIDE_HOST
name 198.51.100.5 OUTSIDE_HOST
object network SERVER
 host INSIDE_HOST
object network SERVER
 nat (inside, outside) static OUTSIDE_HOST
""")
    graph = result.canonical.nat
    assert graph.coverage_status == NatCoverageStatus.COMPLETE, result.canonical.issues
    assert [obj.cidr for obj in result.canonical.objects if obj.cidr] == [
        "10.0.0.5/32",
        "198.51.100.5/32",
    ]
    assert parsed.nat_rules[0].text == " nat (inside, outside) static OUTSIDE_HOST"


def test_explicit_manual_position_conflict_is_reported():
    parsed, result = _normalize("""
nat (inside,outside) after-auto 2 source dynamic any interface
nat (inside,outside) after-auto 1 source dynamic any interface
""")
    assert [item.sequence for item in parsed.nat_rules] == [2, 1]
    assert result.canonical.nat.coverage_status == NatCoverageStatus.PARTIAL
    assert "conflicts with running-config order" in result.canonical.issues[0].message
