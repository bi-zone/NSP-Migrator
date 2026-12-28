import json
from types import SimpleNamespace
from uuid import uuid4

from streamlit.testing.v1 import AppTest

from app.modules.canonical.nat.domain.enums import NatMatchMode, NatNormalizationStatus
from app.modules.mapping.application.nat.models import NatRuleProjection


def test_mapped_table_groups_directions_and_selects_by_visible_index():
    forward_id = uuid4()

    def source(rule_id, origin):
        return SimpleNamespace(
            rule=SimpleNamespace(
                id=rule_id,
                name="WEB",
                enabled=True,
                reverse_of_rule_id=origin,
                normalization_status=NatNormalizationStatus.RESOLVED,
                match_mode=NatMatchMode.ALL,
            ),
            operands=[],
            translations=[],
        )

    forward = NatRuleProjection(
        source(forward_id, None),
        {
            "name": "WEB",
            "activated": True,
            "nat_type": "bidir",
            "endpoint": {"src_zone": {"zones": []}, "dst_zone": {"zones": [9]}},
        },
        needs_mapping=["Confirm source zone"],
        field_issues={"src_zone": "mapping"},
    )
    combined = NatRuleProjection(
        source(uuid4(), forward_id),
        {"name": "WEB", "activated": True},
        combined_into_rule_id=forward_id,
    )
    other = NatRuleProjection(
        source(uuid4(), None),
        {**forward.target, "name": "Other", "nat_type": "snat"},
    )
    app = AppTest.from_string("""
import streamlit as st
from streamlit_app.components.mapped_rules.nat import _render_tables
selected = _render_tables(st.session_state.scope_id, st.session_state.rules, [])
st.session_state.selected = selected.source.rule.id if selected else None
""")
    app.session_state.scope_id = uuid4()
    app.session_state.rules = [forward, combined, other]
    app.run(timeout=15)
    assert not app.exception
    mapped = app.dataframe[0].value
    assert list(mapped["Type"]) == ["Bidirectional", "snat"]
    assert list(mapped["Order"]) == [1, 3]
    assert mapped.iloc[0]["Source zone"] == "Select a zone"
    assert mapped.iloc[0]["Destination zone"] == "Zone (#9)"
    assert list(app.dataframe[1].value["Direction"]) == ["Bidirectional", "Forward"]

    for index, item in enumerate([forward, other]):
        states = app._tree.get_widget_states()
        widget = states.widgets.add()
        widget.id = app.dataframe[0].proto.id
        widget.string_value = json.dumps(
            {"selection": {"rows": [index], "columns": [], "cells": []}}
        )
        app._run(states)
        assert not app.exception
        assert app.session_state.selected == item.source.rule.id


def test_nat_any_source_can_be_assigned_all_zones_or_a_subset(monkeypatch):
    from app.modules.canonical.nat.domain.enums import (
        NatAction,
        NatEgressMode,
        NatOperandOperator,
        NatOperandRole,
    )
    from streamlit_app.components.mapped_rules import nat

    rule = SimpleNamespace(
        id=uuid4(),
        action=NatAction.NO_TRANSLATION,
        match_side=None,
        egress_mode=NatEgressMode.ROUTED,
    )
    outside = SimpleNamespace(
        role=NatOperandRole.ROUTED_EGRESS_INTERFACE,
        operator=NatOperandOperator.IN,
        id=uuid4(),
        target_interface_id=uuid4(),
        target_interface=SimpleNamespace(name="outside"),
    )
    source = SimpleNamespace(rule=rule, operands=[outside], translations=[])
    scope = SimpleNamespace(
        id=uuid4(), interface_zones={outside.id: (11,)}, interface_zone_hints={}
    )
    saved = []

    def save(command, message):
        saved.append(command)
        scope.interface_zones.update(command.assignments)

    monkeypatch.setattr(nat, "_save_zone_assignment", save)
    app = AppTest.from_string(
        """
import streamlit as st
from streamlit_app.components.mapped_rules.nat import _render_rule_zone_form
_render_rule_zone_form(st.session_state.scope, st.session_state.item, st.session_state.zones)
""",
        default_timeout=15,
    )
    app.session_state.scope = scope
    app.session_state.item = NatRuleProjection(source, {"nat_type": "twice"})
    app.session_state.zones = [
        SimpleNamespace(id=index, name=name)
        for index, name in enumerate(["LAN", "WAN", "Overlay", "RA VPN"], 10)
    ]
    app.run()
    assert not app.exception
    assert set(app.selectbox[0].options) == {"Source", "Destination"}
    app.selectbox[0].select(NatOperandRole.INGRESS_INTERFACE).run()
    assert app.multiselect[0].label == "Source zone · Any"
    app.button[0].click().run()
    assert not app.exception
    [any_id] = saved[0].assignments
    assert saved[0].assignments[any_id] == (10, 11, 12, 13)
    app.multiselect[0].set_value([10, 12])
    next(b for b in app.button if b.label == "Save Source zones").click().run()
    assert not app.exception
    assert scope.interface_zones == {outside.id: (11,), any_id: (10, 12)}
