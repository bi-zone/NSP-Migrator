import json
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from app.integrations.sdwan_csp_api.gateways.enums import (
    SdwanDeviceObjectType,
    SdwanZoneType,
)
from app.integrations.sdwan_csp_api.gateways.models import (
    SdwanDeviceObject,
    SdwanFullCatalog,
    SdwanZone,
)
from app.modules.canonical.nat.application.dto import CanonicalNatRuleDetailDTO
from app.modules.mapping.application.nat.projection import (
    build_nat_mapping_projection,
)
from app.modules.mapping.domain.entities import MappingScope
from app.modules.mapping.domain.enums import MappingScopeRulesPriority
from app.modules.mapping.domain.nat_scope import NatMappingScope
from app.modules.mapping.ports.canonical_reader.schemas import CanonicalScopeEntities
from streamlit_app.components.canonical import migration_setup, nat_rules
from streamlit_app.components.canonical.snapshots import MappedSourceSnapshot
from streamlit_app.components.mapped_rules import nat as mapped_nat
from streamlit_app.components.mapped_rules.cache import SdwanCatalogTableRow
from streamlit_app.components.trace.view_model import build_canonical_url
from streamlit_app.views import (
    canonical_nat_rules,
    canonical_rules,
    mapped_rules,
    trace_rules,
)


def _mapped_snapshot(name, version, source=None):
    source = source or SimpleNamespace(
        id=uuid4(), source_name=name, file_name="asa.cfg", created_at=datetime.now(UTC)
    )
    return MappedSourceSnapshot(
        source=source,
        canonical=SimpleNamespace(id=uuid4(), normalizer_version=version),
    )


def test_nat_trace_link_uses_historical_snapshot_and_toggle_keeps_configuration(
    monkeypatch,
):
    first = _mapped_snapshot("First source", "0.3")
    latest = _mapped_snapshot("Second source", "0.3")
    historical = _mapped_snapshot("Second source", "0.2", source=latest.source)
    rule_id = uuid4()
    monkeypatch.setattr(
        trace_rules, "_load_mapped_snapshot_options", lambda: [first, latest]
    )
    monkeypatch.setattr(nat_rules, "load_linked_snapshot", lambda *_: historical)
    monkeypatch.setattr(
        trace_rules.nat,
        "render",
        lambda snapshot, *, linked_id, load_source_text: st.text(
            f"NAT {snapshot.id} {linked_id}"
        ),
    )
    monkeypatch.setattr(
        trace_rules,
        "_render_fw",
        lambda source_id, snapshot_id, deep_link: st.text(
            f"FW {source_id} {snapshot_id}"
        ),
    )

    app = AppTest.from_string(
        "from streamlit_app.views.trace_rules import render\nrender()"
    )
    app.run()
    assert not app.exception
    assert app.segmented_control[0].value == "FW"
    app.query_params.update(
        {
            "source_snapshot_id": str(latest.source.id),
            "canonical_snapshot_id": str(historical.canonical.id),
            "canonical_kind": "nat_rule",
            "canonical_id": str(rule_id),
        }
    )
    app.run()
    assert not app.exception
    assert app.segmented_control[0].value == "NAT"
    assert app.text[0].value == f"NAT {historical.canonical.id} {rule_id}"

    app.segmented_control[0].set_value("FW").run()
    assert not app.exception
    assert not app.query_params
    assert app.text[0].value == f"FW {latest.source.id} {latest.canonical.id}"

    app.segmented_control[0].set_value("NAT").run()
    assert not app.exception
    assert app.text[0].value == f"NAT {latest.canonical.id} None"


def test_canonical_nat_url_preserves_rule_and_snapshot():
    canonical_id = str(uuid4())
    url = urlparse(
        build_canonical_url(
            source_snapshot_id=str(uuid4()),
            canonical_snapshot_id=canonical_id,
            canonical_kind="nat_rule",
            canonical_id=str(uuid4()),
        )
    )
    assert url.path == "/canonical-nat-rules"
    assert parse_qs(url.query)["canonical_snapshot_id"] == [canonical_id]


def test_canonical_nat_selection_survives_filters_and_reaches_mapped_rules(monkeypatch):
    from app.modules.canonical.application.dto import (
        CanonicalInterfaceSummaryDTO,
        PaginationDTO,
    )
    from app.modules.canonical.domain.enums import NatCoverageStatus
    from app.modules.canonical.nat.application.mappers import (
        operand_to_dto,
        operand_to_hydrated_dto,
        rule_to_dto,
        translation_to_hydrated_dto,
    )
    from app.modules.canonical.nat.domain.enums import (
        NatAddressMode,
        NatAddressSource,
        NatEgressMode,
        NatOperandRole,
        NatPortMode,
        NatTranslationSide,
    )
    from app.modules.imports.cisco_asa.adapters.normalizer import (
        CiscoAsaNormalizerAdapter,
    )
    from app.modules.imports.cisco_asa.adapters.parser import CiscoAsaParserAdapter
    from app.modules.mapping.application.nat.zones import (
        AssignNatRuleZonesCommand,
    )

    selected = _mapped_snapshot("ASA import", "0.3")
    selected.canonical.nat_coverage_status = NatCoverageStatus.COMPLETE
    raw = "nat (inside,outside) source dynamic any interface"
    config = CiscoAsaParserAdapter().parse(raw)
    graph = (
        CiscoAsaNormalizerAdapter()
        .normalize(config, source_snapshot_id=selected.source.id)
        .canonical.nat
    )
    original = graph.rules[0]
    rule = rule_to_dto(original)
    operands = [operand_to_dto(operand) for operand in graph.operands]
    translations = [
        translation_to_hydrated_dto(
            row,
            target_object=None,
            original_address_object=None,
            target_interface=SimpleNamespace(name="outside"),
        )
        for row in graph.translations
    ]
    row = SimpleNamespace(
        **{key: getattr(rule, key) for key in rule.__slots__},
        operands=operands,
        translations=translations,
    )
    rows = [row] + [
        SimpleNamespace(**{**vars(row), "id": uuid4(), "name": f"NAT rule {index}"})
        for index in range(1, 31)
    ]
    detail = SimpleNamespace(
        rule=rule,
        operands=operands,
        translations=translations,
        egress_override_interface=None,
    )
    queries = []

    async def list_rules(query):
        queries.append(query)
        total = 31 if query.filters.enabled is None else 0
        return SimpleNamespace(
            rules=rows[query.pagination.offset : query.pagination.offset + 30]
            if total
            else [],
            pagination=PaginationDTO(
                query.pagination.limit, query.pagination.offset, total
            ),
        )

    def handler(value):
        async def execute(*args, **kwargs):
            return value

        return lambda: SimpleNamespace(execute=execute)

    monkeypatch.setattr(canonical_rules, "load_mapped_snapshots", lambda: [selected])
    monkeypatch.setattr(canonical_nat_rules, "nat_issues", lambda _: [])
    monkeypatch.setattr(nat_rules, "get_canonical_nat_stages", handler(graph.stages))
    monkeypatch.setattr(
        nat_rules, "get_canonical_nat_rule_sets", handler(graph.rule_sets)
    )
    monkeypatch.setattr(nat_rules, "get_canonical_nat_rule", handler(detail))
    monkeypatch.setattr(
        nat_rules,
        "get_canonical_nat_rules",
        lambda: SimpleNamespace(execute=list_rules),
    )

    profile_id = uuid4()
    monkeypatch.setattr(
        migration_setup,
        "get_csp_profiles",
        handler(
            SimpleNamespace(profiles=[SimpleNamespace(id=profile_id, name="Test CSP")])
        ),
    )
    monkeypatch.setattr(
        migration_setup,
        "get_discover_allowed_vpcs",
        handler(
            SimpleNamespace(
                vpcs=[
                    SimpleNamespace(
                        vpc_id="vpc", project_name=None, customer_name=None
                    ),
                ]
            )
        ),
    )
    target = SdwanDeviceObject("group", "Test group", SdwanDeviceObjectType.GROUP, None)
    monkeypatch.setattr(migration_setup, "_load_targets", lambda *_: [target])
    created = []

    async def create(command):
        created.append(command)
        return SimpleNamespace(nat_mapping_scope_id=scope_id)

    scope_id = uuid4()
    ingress = next(
        row for row in graph.operands if row.role == NatOperandRole.INGRESS_INTERFACE
    )
    interface = CanonicalInterfaceSummaryDTO(
        ingress.target_interface_id, "inside", "inside", []
    )
    source_rules = tuple(
        CanonicalNatRuleDetailDTO(
            replace(rule, id=item.id, name=item.name),
            [
                operand_to_hydrated_dto(
                    replace(ingress, id=uuid4(), rule_id=item.id),
                    target_object=None,
                    target_zone=None,
                    target_interface=interface,
                )
            ],
            translations,
        )
        for item in (rows[1], rows[30])
    )
    monkeypatch.setattr(
        nat_rules,
        "get_nat_mapping_selection",
        handler(
            SimpleNamespace(
                rules=tuple(
                    replace(source_rules[0], rule=replace(rule, id=item.id, name=item.name))
                    for item in rows
                ),
                objects=[],
                interface_zone_hints={interface.id: "Canonical LAN"},
            )
        ),
    )
    scope = NatMappingScope(
        id=scope_id,
        title="NAT migration",
        canonical_snapshot_id=selected.canonical.id,
        source_rules=source_rules,
        created_at=datetime.now(UTC),
        catalog_fingerprint="mock",
        entities=CanonicalScopeEntities([], [], []),
        rule_service_ids={},
        interface_zone_hints={interface.id: "Canonical LAN"},
        reverse_origin_ids=set(),
        any_address_id=None,
        csp_profile_id=profile_id,
        vpc_id="vpc",
        sdwan_target_id=target.dev_obj_id,
        sdwan_target_name=target.name,
        rules_priority=MappingScopeRulesPriority.POST,
    )
    monkeypatch.setattr(
        canonical_nat_rules,
        "get_create_nat_mapping_scope",
        lambda: SimpleNamespace(execute=create),
    )

    async def list_recent():
        return [scope]

    fw_scope = MappingScope.create_header(
        title="FW test",
        canonical_snapshot_id=selected.canonical.id,
        csp_profile_id=profile_id,
        vpc_id="vpc",
        sdwan_target_id="group",
        rules_priority=MappingScopeRulesPriority.POST,
        catalog_fingerprint="mock",
    )
    monkeypatch.setattr(
        mapped_rules,
        "get_mapping_scopes",
        handler(SimpleNamespace(mapping_scopes=[fw_scope])),
    )
    monkeypatch.setattr(
        mapped_rules,
        "get_nat_mapping_scope",
        lambda: SimpleNamespace(list_recent=list_recent),
    )
    monkeypatch.setattr(mapped_rules, "_render_fw", lambda _: st.text("FW mapping"))
    catalog = SdwanFullCatalog(
        [SdwanZone(9, 9, "LAN", SdwanZoneType.LAN), SdwanZone(10, 10, "Overlay", SdwanZoneType.WGD)],
        [], [], [],
    )
    monkeypatch.setattr(
        mapped_nat,
        "load_cached_nat_projection",
        lambda _: build_nat_mapping_projection(scope, [], catalog),
    )
    monkeypatch.setattr(
        mapped_nat,
        "load_cached_sdwan_catalog_rows",
        lambda *_: [
            SdwanCatalogTableRow(str(zone.id), zone.name, zone.type.value, zone_type=zone.type)
            for zone in catalog.zones
        ],
    )

    rule_saves = []

    async def assign(command):
        nonlocal scope
        assert command.scope_id == scope.id
        if isinstance(command, AssignNatRuleZonesCommand):
            rule_saves.append(command)
            scope = replace(scope, interface_zones=scope.interface_zones | command.assignments)
            return
        assert command.direction == NatOperandRole.INGRESS_INTERFACE
        assert command.zone_ids == (9,)
        scope = replace(
            scope,
            interface_zones={
                row.id: command.zone_ids
                for item in scope.source_rules
                for row in item.operands
            },
        )

    monkeypatch.setattr(
        mapped_nat,
        "get_assign_nat_interface_zones",
        lambda: SimpleNamespace(execute=assign),
    )

    app = AppTest.from_string(
        """
import streamlit as st
from streamlit_app.views.canonical_rules import render_legacy_nat
from streamlit_app.views.mapped_rules import page

st.navigation([st.Page(render_legacy_nat, default=True), page()]).run()
"""
    ).run()
    assert not app.exception
    assert app.segmented_control[0].value == "NAT"
    table = app.dataframe[0].value
    assert list(table["Original packet"].columns) == [
        "Source zone", "Destination zone", "Source address", "Destination address", "Service"
    ]
    assert list(table["Translated packet"].columns) == [
        "Source address", "Destination address", "Source port", "Destination port"
    ]
    assert list(table.columns[:3]) == [
        ("Rule", "Seq number"),
        ("Rule", "Name"),
        ("Rule", "Status"),
    ]
    mode_index = table.columns.get_loc(("NAT modes", "DNAT mode"))
    assert table.columns[mode_index + 1] == ("", "NAT type")
    assert table.columns[-1] == ("", "Description")
    config = json.loads(app.dataframe[0].proto.columns)
    assert all(config[f"_pos:{i}"]["pinned"] for i in range(1, 4))
    assert not config.get("_pos:4", {}).get("pinned")
    first = table.iloc[0]
    assert first["Original packet", "Service"] == "Any"
    assert first["Original packet", "Source address"] == "Any"
    assert first["Translated packet", "Source address"] == "outside (IPv4)"
    assert first["Original packet", "Source zone"] == "Canonical LAN (interface inside)"
    assert first["Translated packet", "Destination port"] == "Unchanged"
    assert first["Rule", "Seq number"] == "1.1"
    assert first["", "NAT type"] == "SNAT"
    assert first["NAT modes", "SNAT mode"] == "Dynamic"
    assert first["NAT modes", "DNAT mode"] == "—"
    assert any(tab.label == "Service" for tab in app.tabs)
    inspector = next(widget for widget in app.selectbox if widget.label == "Rule on this page")
    inspector.set_value(rows[1].id).run()
    assert any(header.value == rows[1].name for header in app.subheader)
    assert any(node.label == "Open rule in Trace" for node in app.get("link_button"))
    assert app.session_state[canonical_nat_rules.NAT_SELECTION_KEY] == set()

    def select_rows(indices):
        # AppTest exposes dataframe data but has no row selection method.
        states = app._tree.get_widget_states()
        widget = states.widgets.add()
        widget.id = app.dataframe[0].proto.id
        widget.string_value = json.dumps(
            {"selection": {"rows": indices, "columns": [], "cells": []}}
        )
        app._run(states)
        assert not app.exception

    select_rows([0, 1])
    assert len(app.session_state[canonical_nat_rules.NAT_SELECTION_KEY]) == 2
    next(button for button in app.button if button.label == "Next").click().run()
    assert not app.exception
    assert queries[-1].pagination.offset == 30
    select_rows([0])

    def activity():
        return next(widget for widget in app.selectbox if widget.label == "Activity")

    activity().set_value(False).run()
    assert not app.exception
    assert queries[-1].pagination.offset == 0
    assert queries[-1].filters.enabled is False
    assert "No NAT rules match" in app.info[0].value
    assert any("Selected for migration: 3" in node.value for node in app.caption)
    assert any(widget.label == "CSP profile" for widget in app.selectbox)

    activity().set_value(None).run()
    assert json.loads(app.dataframe[0].proto.selection_default)["selection"][
        "rows"
    ] == [0, 1]
    select_rows([1])
    activity().set_value(False).run()
    assert any("Selected for migration: 2" in node.value for node in app.caption)

    next(
        widget for widget in app.text_input if widget.label == "Migration name"
    ).set_value("NAT migration").run()
    next(widget for widget in app.selectbox if widget.label == "Install On").set_value(
        "group"
    ).run()
    next(
        button for button in app.button if button.label == "Prepare NAT mapping"
    ).click().run()

    assert not app.exception
    assert len(created) == 1
    assert set(created[0].canonical_nat_rule_ids) == {rows[1].id, rows[30].id}
    assert created[0].csp_profile_id == profile_id
    assert created[0].vpc_id == "vpc"
    assert created[0].sdwan_target_id == target.dev_obj_id
    assert created[0].rules_priority == MappingScopeRulesPriority.POST
    assert app.title[0].value == "Mapped rules · NAT"
    assert list(app.dataframe[0].value["Rule"]) == [rows[1].name, rows[30].name]
    assert list(app.dataframe[1].value["Rule"]) == [rows[1].name, rows[30].name]

    app = AppTest.from_string(
        "from streamlit_app.views.mapped_rules import render\nrender()"
    ).run()
    app.selectbox(key=mapped_rules.MAPPING_SCOPE_ID_KEY).set_value(
        str(fw_scope.id)
    ).run()
    assert not app.exception
    assert app.title[0].value == "Mapped rules · FW"
    app.selectbox(key=mapped_rules.MAPPING_SCOPE_ID_KEY).set_value(str(scope.id)).run()
    assert not app.exception
    assert app.title[0].value == "Mapped rules · NAT"
    canonical_before = app.dataframe[1].value.copy()
    mapped_before = app.dataframe[0]
    assert "Выберите зону источника" in mapped_before.value.iloc[0]["Issues"]
    assert mapped_before.value.iloc[0]["Source zone"] == "Select a zone"
    styles_before = mapped_before.proto.arrow_data.styler.styles
    assert "background-color" in styles_before
    assert "row0_col3" in styles_before
    select_rows([0])
    assert any("Canonical match criteria" in node.value for node in app.markdown)
    app.multiselect[0].set_value([9])
    next(
        button for button in app.button if button.label == "Assign zones"
    ).click().run()
    assert not app.exception
    assert app.dataframe[1].value.equals(canonical_before)
    mapped_after = app.dataframe[0]
    assert mapped_after.value.iloc[0]["Source zone"] == "LAN (#9)"
    assert "Выберите зону источника" not in mapped_after.value.iloc[0]["Issues"]
    assert mapped_after.proto.arrow_data.styler.styles != styles_before
    assert any("Source zone · LAN (#9)" in node.value for node in app.text)
    assert any(
        "Source zones confirmed" in notice.value and "LAN" in notice.value
        for notice in app.success
    )

    source_rule = scope.source_rules[0]
    ingress_operand = source_rule.operands[0]
    egress_operand = replace(
        ingress_operand, id=uuid4(), role=NatOperandRole.ROUTED_EGRESS_INTERFACE
    )
    dnat = replace(
        source_rule.translations[0],
        side=NatTranslationSide.DESTINATION,
        address_mode=NatAddressMode.PRESERVE,
        address_source=NatAddressSource.NONE,
        port_mode=NatPortMode.PRESERVE,
        target_interface_id=None,
        target_interface=None,
    )
    scope = replace(
        scope,
        source_rules=(
            replace(
                source_rule,
                operands=[ingress_operand, egress_operand],
                translations=[dnat],
            ),
        ),
    )
    app.run()
    assert not app.exception
    assert app.dataframe[0].value.iloc[0]["Destination zone"] == "Not applicable"
    assert any("RR.NAT.08" in notice.value for notice in app.error)
    assert all("Destination" not in widget.options for widget in app.selectbox)

    outside = CanonicalInterfaceSummaryDTO(uuid4(), "outside-open", "outside-open", [])
    scope = replace(
        scope,
        sdwan_target_type=SdwanDeviceObjectType.DEVICE,
        rules_priority=MappingScopeRulesPriority.LOCAL,
        source_rules=(
            replace(
                source_rule,
                rule=replace(
                    source_rule.rule,
                    egress_mode=NatEgressMode.OVERRIDE,
                    egress_override_interface_id=outside.id,
                ),
                egress_override_interface=outside,
                translations=[
                    replace(
                        source_rule.translations[0],
                        target_interface_id=outside.id,
                        target_interface=outside,
                    ),
                    replace(
                        dnat,
                        address_mode=NatAddressMode.STATIC,
                        address_source=NatAddressSource.OBJECT,
                    ),
                ],
            ),
        ),
    )
    app.run()
    assert not app.exception
    assert app.dataframe[0].value.iloc[0]["Destination zone"] == "Select a zone"
    assert any(widget.options == ["Source", "Destination"] for widget in app.selectbox)
    assert not any(widget.options == ["Destination"] for widget in app.selectbox)
    source_zones = next(widget for widget in app.multiselect if widget.label == "Source zone · inside")
    assert not any(widget.label.startswith("Destination zone (SNAT)") for widget in app.multiselect)
    assert source_zones.value == [9]
    source_zones.set_value([10])
    next(button for button in app.button if button.label == "Save Source zones").click().run()
    assert not app.exception
    assert app.dataframe[0].value.iloc[0]["Source zone"] == "Overlay (#10)"
    assert app.dataframe[0].value.iloc[0]["Destination zone"] == "Select a zone"

    next(widget for widget in app.selectbox if (widget.key or "").startswith("nat_rule_zone_direction_")).set_value(
        NatOperandRole.ROUTED_EGRESS_INTERFACE
    ).run()
    destination_zones = next(
        widget for widget in app.multiselect
        if widget.label == "Destination zone (SNAT) · outside-open"
    )
    assert destination_zones.options == ["LAN"]
    assert not any(widget.label == "Source zone · inside" for widget in app.multiselect)
    destination_zones.set_value([9])
    next(button for button in app.button if button.label == "Save Destination zones").click().run()
    assert not app.exception
    assert [command.assignments for command in rule_saves] == [
        {ingress_operand.id: (10,)},
        {source_rule.rule.id: (9,)},
    ]
    assert app.dataframe[0].value.iloc[0]["Source zone"] == "Overlay (#10)"
    assert app.dataframe[0].value.iloc[0]["Destination zone"] == "LAN (#9)"
    assert not any(
        "Для SNAT в режиме Output interface нужна зона назначения LAN или WAN" in notice.value
        for notice in app.error
    )
    assert any(
        "SNAT · Output interface · Source becomes the IP" in node.value
        for node in app.text
    )

    # A previously saved zone can become invalid after a catalog change.
    scope = replace(
        scope, interface_zones=scope.interface_zones | {source_rule.rule.id: (10,)}
    )
    app.run()
    assert not app.exception
    assert app.dataframe[0].value.iloc[0]["Destination zone"] == "Overlay (#10)"
    assert "Несовместимые зоны · Overlay" in app.dataframe[0].value.iloc[0]["Issues"]
    assert any(
        "Для SNAT в режиме Output interface нужна зона назначения LAN или WAN" in notice.value
        for notice in app.error
    )
    assert any("LLD FR.NAT.02.27" in node.value for node in app.caption)


def test_canonical_mode_switch_keeps_historical_snapshot_and_separate_selection(
    monkeypatch,
):
    first = _mapped_snapshot("First source", "0.3")
    latest = _mapped_snapshot("Second source", "0.3")
    historical = _mapped_snapshot("Second source", "0.2", source=latest.source)
    rule_id = uuid4()
    monkeypatch.setattr(
        canonical_rules, "load_mapped_snapshots", lambda: [first, latest]
    )
    monkeypatch.setattr(canonical_rules, "load_linked_snapshot", lambda *_: historical)
    monkeypatch.setattr(
        canonical_rules,
        "_render_fw",
        lambda context, *_: st.text(f"FW {context.canonical_snapshot_id}"),
    )
    monkeypatch.setattr(
        canonical_rules,
        "render_nat",
        lambda selected, *, deep_link: st.text(
            f"NAT {selected.canonical.id} {deep_link.canonical_id if deep_link else None}"
        ),
    )

    app = AppTest.from_string(
        "from streamlit_app.views.canonical_rules import render\nrender()"
    ).run()
    assert app.text[0].value == f"FW {first.canonical.id}"
    app.query_params.update(
        {
            "source_snapshot_id": str(latest.source.id),
            "canonical_snapshot_id": str(historical.canonical.id),
            "canonical_kind": "nat_rule",
            "canonical_id": str(rule_id),
        }
    )
    app.run()
    assert not app.exception
    assert app.text[0].value == f"NAT {historical.canonical.id} {rule_id}"
    app.session_state[canonical_nat_rules.NAT_SELECTION_KEY] = {str(rule_id)}
    app.session_state["canonical_selected_rule_ids"] = {"fw-selection"}
    app.segmented_control[0].set_value("FW").run()
    assert not app.exception
    assert not app.query_params
    assert app.text[0].value == f"FW {historical.canonical.id}"
    app.segmented_control[0].set_value("NAT").run()
    assert app.text[0].value == f"NAT {historical.canonical.id} None"
    assert app.session_state[canonical_nat_rules.NAT_SELECTION_KEY] == {str(rule_id)}
    assert app.session_state["canonical_selected_rule_ids"] == {"fw-selection"}

    app.selectbox[0].set_value(str(latest.source.id)).run()
    assert not app.exception
    assert app.text[0].value == f"NAT {latest.canonical.id} None"
    assert app.session_state[canonical_nat_rules.NAT_SELECTION_KEY] == set()
    assert app.session_state["canonical_selected_rule_ids"] == set()


def test_fw_policy_table_uses_status_colors_without_custom_palette(monkeypatch):
    original = st.get_option

    def get_option(key):
        if key.startswith(("theme.light.yellow", "theme.dark.yellow")):
            return None
        return original(key)

    monkeypatch.setattr(st, "get_option", get_option)
    app = AppTest.from_string(
        """
import pandas as pd
import streamlit as st
from streamlit_app.components.mapped_rules.paired_tables import _style_policy_dataframe
from streamlit_app.components.mapped_rules.utils import StatusStyleColor

columns = ["src_zone", "dst_zone", "src_object", "dst_object", "service"]
frame = pd.DataFrame([{"status": "Needs mapping", **dict.fromkeys(columns, "—")}])
yellow = StatusStyleColor.YELLOW
st.dataframe(_style_policy_dataframe(
    frame,
    role_styles_by_row=[dict.fromkeys(columns, yellow)],
    status_styles_by_row=[yellow],
))
"""
    ).run()
    assert not app.exception
    assert (
        "background-color: #FFF0C2" in app.dataframe[0].proto.arrow_data.styler.styles
    )


@pytest.mark.parametrize(
    ("needs_creation", "status"), [(True, "создастся при отправке"), (False, "уже есть в CSP")]
)
def test_snat_host_range_keeps_shared_object_editor(monkeypatch, needs_creation, status):
    result_id, scope_id = uuid4(), uuid4()
    details = object()
    opened = []

    def load_details(scope, result):
        assert (scope, result) == (scope_id, result_id)
        return details

    monkeypatch.setattr(mapped_nat, "load_cached_mapping_result_details", load_details)
    monkeypatch.setattr(
        mapped_nat, "render_selected_mapping_result_editor", lambda **kwargs: opened.append(kwargs)
    )
    app = AppTest.from_string(
        f"""
from ipaddress import IPv4Address
from types import SimpleNamespace
from uuid import UUID
from app.modules.mapping.application.nat.models import NatOperandMapping, NatSingleHostRange
from app.modules.mapping.domain.enums import MappingEntityType
from streamlit_app.components.mapped_rules.nat import _render_object_details

row = NatOperandMapping(
    role="SNAT translated address",
    entity_type=MappingEntityType.ADDR,
    canonical_name="ASA host",
    result=SimpleNamespace(id=UUID("{result_id}")),
    target_details=None,
    field="snat",
    canonical_value="192.0.2.1/32",
)
item = SimpleNamespace(
    source=SimpleNamespace(rule=SimpleNamespace(id=UUID(int=1))),
    mappings=[row],
    snat_host_range=NatSingleHostRange(IPv4Address("192.0.2.1"), needs_creation={needs_creation}),
)
_render_object_details(UUID("{scope_id}"), item)
"""
    ).run()
    assert not app.exception
    assert app.dataframe[0].value.iloc[0]["Status"] == (
        f"Host → ip_range · 192.0.2.1–192.0.2.1 ({status})"
    )
    states = app._tree.get_widget_states()
    widget = states.widgets.add()
    widget.id = app.dataframe[0].proto.id
    widget.string_value = json.dumps(
        {"selection": {"rows": [0], "columns": [], "cells": []}}
    )
    app._run(states)
    assert not app.exception
    assert app.expander[0].label == "Edit shared object mapping"
    assert len(opened) == 1
    assert opened[0]["details"] is details
