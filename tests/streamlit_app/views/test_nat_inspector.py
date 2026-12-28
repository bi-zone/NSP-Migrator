import json
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

from streamlit.testing.v1 import AppTest

from app.modules.canonical.application.dto import CanonicalObjectDTO
from app.modules.canonical.domain.enums import ObjectFamily, ObjectKind
from app.modules.canonical.nat.domain.enums import NatMatchMode, NatNormalizationStatus
from app.modules.reports.application.dto import ReportRuleDTO
from app.modules.reports.domain.enums import ReportRuleMigrationResult
from app.modules.reports.domain.value_objects import (
    NatReportDetails,
    NatRewriteSnapshot,
)
from streamlit_app.components.canonical.nat_rules import _nat_columns, packet_fields


def test_unresolved_rule_does_not_imply_any_or_preserved_packet():
    detail = SimpleNamespace(
        rule=SimpleNamespace(
            normalization_status=NatNormalizationStatus.UNRESOLVED,
            match_mode=NatMatchMode.OPERANDS,
        ),
        operands=[],
        translations=[],
        egress_override_interface=None,
    )
    assert set(packet_fields(detail, {}).values()) == {"Unresolved"}
    assert _nat_columns(detail)["NAT type"] == "Unresolved"


def test_nat_columns_distinguish_sides_and_port_only_changes():
    detail = SimpleNamespace(
        rule=SimpleNamespace(normalization_status=NatNormalizationStatus.RESOLVED),
        translations=[],
    )
    assert _nat_columns(detail)["NAT type"] == "No NAT"
    detail.translations.append(
        SimpleNamespace(side="destination", address_mode="preserve", port_mode="fixed")
    )
    assert _nat_columns(detail)["NAT type"] == "DNAT"
    assert _nat_columns(detail)["DNAT mode"] == "Port only (fixed)"
    detail.translations[0].address_mode = "static"
    source = SimpleNamespace(side="source", address_mode="dynamic")
    detail.translations.extend([source, source])
    assert _nat_columns(detail) == {
        "NAT type": "Twice NAT",
        "SNAT mode": "Dynamic",
        "DNAT mode": "Static",
    }


def test_nat_details_show_matching_fields_and_explicit_alternatives():
    app = AppTest.from_string("""
import streamlit as st
from types import SimpleNamespace
from streamlit_app.components.canonical.nat_rules import render_conditions

rule = SimpleNamespace(egress_mode="routed", proxy_arp_mode=None, dns_rewrite=False, match_side=None)
render_conditions(SimpleNamespace(rule=rule, operands=st.session_state.rows,
                                  translations=[], egress_override_interface=None))
""")
    row = SimpleNamespace(
        role="ip_version",
        clause_no=1,
        operator="in",
        protocol_number=None,
        ip_version=4,
    )
    app.session_state.rows = [row]
    app.run()
    assert not app.exception
    assert list(app.dataframe[0].value.columns) == ["Field", "Value"]
    assert app.dataframe[0].value.iloc[0].tolist() == ["IP version", "IPv4"]
    assert any("Traffic matching" in item.value for item in app.markdown)
    assert not app.caption

    other = SimpleNamespace(
        role="ip_version",
        clause_no=2,
        operator="not_in",
        protocol_number=None,
        ip_version=6,
    )
    app.session_state.rows = [row, other]
    app.run()
    assert not app.exception
    assert any(item.value == "**OR**" for item in app.markdown)
    assert app.dataframe[1].value.iloc[0].tolist() == ["IP version", "Except IPv6"]


def test_dynamic_pat_display_preserves_optional_port_range():
    from streamlit_app.components.canonical.nat_rules import translation_summary

    row = SimpleNamespace(
        address_mode="preserve",
        port_mode="allocate",
        fixed_port=None,
        port_offset=None,
        allocate_port_from=None,
        allocate_port_to=None,
        trigger="always",
    )
    assert translation_summary(row) == "Dynamic (PAT)"
    row.allocate_port_from, row.allocate_port_to = 1024, 65535
    assert translation_summary(row) == "Dynamic (PAT) · 1024–65535"


def test_nat_group_and_leaf_show_values():
    snapshot = uuid4()
    group = CanonicalObjectDTO(
        uuid4(), snapshot, "group", ObjectFamily.ADDR, ObjectKind.ADDR_GROUP, "VPN"
    )
    leaf = CanonicalObjectDTO(
        uuid4(),
        snapshot,
        "leaf",
        ObjectFamily.ADDR,
        ObjectKind.SUBNET,
        "Branch",
        parent_ids=(group.id,),
        cidr="192.0.2.0/24",
    )
    app = AppTest.from_string("""
import streamlit as st
from streamlit_app.views.canonical_nat_rules import _object_cards
objects = st.session_state.objects
_object_cards("Source", list(objects), objects, "Any")
""")
    app.session_state.objects = {group.id: group, leaf.id: leaf}
    app.run()
    assert not app.exception
    assert app.expander[0].label == "Group · VPN"
    assert "Branch · Subnet · 192.0.2.0/24" in app.text[0].value
    assert app.code[0].value == "192.0.2.0/24"


def test_nat_report_groups_saved_packet_fields_and_outcomes(monkeypatch):
    from streamlit_app.components.reports import report_policy_list

    def load(query):
        results = query.filters.migration_results
        rows = [r for r in app.session_state.rules if r.migration_result in results]
        return SimpleNamespace(rules=rows, pagination=SimpleNamespace(total=len(rows)))

    monkeypatch.setattr(report_policy_list, "_load_report_rules", load)
    app = AppTest.from_string(
        """
import streamlit as st
from streamlit_app.components.reports.report_policy_list import render_report_policy_list
render_report_policy_list(st.session_state.report)
""",
        default_timeout=15,
    )
    app.session_state.report = SimpleNamespace(id=uuid4(), title="Test", kind="NAT")
    app.session_state.rules = [
        ReportRuleDTO(
            policy_name="Web",
            action=None,
            priority=5,
            src_zone_names=("LAN",),
            dst_zone_names=(),
            src_addr_values=(),
            dst_addr_values=(),
            service_values=("tcp/8443",),
            migration_result=ReportRuleMigrationResult.PUSHED,
            reason="",
            nat_details=NatReportDetails(
                uuid4(),
                "twice",
                True,
                "pre",
                NatRewriteSnapshot("out_iface", ports=(5700, 6000)),
                NatRewriteSnapshot("static", ("192.0.2.20",), (443, 443)),
            ),
        )
    ]
    rule = app.session_state.rules[0]
    app.session_state.rules += [
        replace(
            rule,
            priority=6,
            service_values=(),
            nat_details=replace(
                rule.nat_details,
                nat_type="bidir",
                snat=NatRewriteSnapshot("static", ("192.0.2.30",)),
            ),
        ),
        replace(
            rule,
            priority=7,
            service_values=(),
            src_zone_names=(),
            migration_result=ReportRuleMigrationResult.COMBINED,
            nat_details=replace(
                rule.nat_details,
                nat_type=None,
                snat=None,
                dnat=None,
                combined_into_rule_id=rule.nat_details.source_rule_id,
                combined_into_name="Web",
            ),
        ),
    ]
    app.run()
    assert not app.exception
    assert len(app.dataframe) == 1
    table = app.dataframe[0].value
    first = table.iloc[0]
    config = json.loads(app.dataframe[0].proto.columns)
    assert all(config[f"_pos:{i}"]["pinned"] for i in range(1, 4))
    assert not config.get("_pos:4", {}).get("pinned")
    assert list(table.columns[:3]) == [
        ("Rule", "Seq number"),
        ("Rule", "Name"),
        ("Rule", "Status"),
    ]
    mode_index = table.columns.get_loc(("NAT modes", "DNAT mode"))
    assert table.columns[mode_index + 1] == ("", "NAT type")
    assert first["Rule", "Seq number"] == 5
    assert first["", "NAT type"] == "Twice NAT"
    assert first["Rule", "Status"] == "Enabled"
    assert first["Original packet", "Service"] == "tcp/8443"
    assert first["Original packet", "Source zone"] == "LAN"
    assert first["Translated packet", "Destination address"] == "192.0.2.20"
    assert first["Translated packet", "Destination port"] == "443"
    assert first["Translated packet", "Source port"] == "5700–6000"
    assert first["NAT modes", "SNAT mode"] == "Out-interface"
    assert first["NAT modes", "DNAT mode"] == "Static"
    assert first["Migration", "Migration result"] == "PUSHED"
    assert table.iloc[1]["", "NAT type"] == "Bidirectional"
    assert table.iloc[1]["Original packet", "Service"] == "Any"
    assert len(table) == 2
    assert "COMBINED" not in app.multiselect[0].options
    assert any("2 total" in caption.value for caption in app.caption)
    app.multiselect[0].select(ReportRuleMigrationResult.FAILED).run()
    assert not app.exception
    assert not app.dataframe
