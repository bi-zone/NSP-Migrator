import json
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

from streamlit.testing.v1 import AppTest

from app.modules.canonical.application.mappers import (
    interface_summary_to_dto,
    object_summary_to_dto,
)
from app.modules.canonical.nat.application.dto import CanonicalNatRuleDetailDTO
from app.modules.canonical.nat.application.mappers import rule_list_item_to_dto
from app.modules.canonical.nat.application.targets import NatTargets
from app.modules.imports.cisco_asa.adapters.normalizer import CiscoAsaNormalizerAdapter
from app.modules.imports.cisco_asa.adapters.parser import CiscoAsaParserAdapter
from streamlit_app.components.canonical import nat_rules


def test_bidirectional_selection_across_pages_and_inspection(monkeypatch):
    raw = """object network WEB
 host 10.0.0.10
 nat (inside,outside) static 203.0.113.10
"""
    canonical = (
        CiscoAsaNormalizerAdapter()
        .normalize(CiscoAsaParserAdapter().parse(raw), source_snapshot_id=uuid4())
        .canonical
    )
    graph = canonical.nat
    targets = NatTargets(
        objects={obj.id: object_summary_to_dto(obj) for obj in canonical.objects},
        interfaces={obj.id: interface_summary_to_dto(obj) for obj in graph.interfaces},
        zones={},
    )
    forward, reverse = [
        rule_list_item_to_dto(
            rule,
            operands=[
                targets.operand(o) for o in graph.operands if o.rule_id == rule.id
            ],
            translations=[
                targets.translation(t)
                for t in graph.translations
                if t.rule_id == rule.id
            ],
        )
        for rule in graph.rules
    ]
    forward.position = 30
    reverse.position = 31
    # The raw pair straddles both the query boundary and the UI page boundary.
    before = [
        replace(forward, id=uuid4(), position=i, name=f"Rule {i}") for i in range(1, 30)
    ]
    unsupported = replace(forward, id=uuid4(), position=32, dns_rewrite=True)
    other = replace(reverse, id=uuid4(), position=33, reverse_of_rule_id=unsupported.id)
    rows = [*before, forward, reverse, unsupported, other]

    def handler(fn):
        async def execute(*args):
            return fn(*args)

        return lambda: SimpleNamespace(execute=execute)

    def query_page(query):
        offset = query.pagination.offset
        return SimpleNamespace(
            rules=rows[offset : offset + 30],
            pagination=SimpleNamespace(total=len(rows)),
        )

    def load_page(snapshot_id, ids):
        return SimpleNamespace(
            rules=tuple(
                CanonicalNatRuleDetailDTO(item, item.operands, item.translations)
                for item in rows
                if item.id in ids
            ),
            interface_zone_hints={},
        )

    monkeypatch.setattr(
        nat_rules, "get_canonical_nat_stages", handler(lambda _: graph.stages)
    )
    monkeypatch.setattr(
        nat_rules, "get_canonical_nat_rule_sets", handler(lambda _: graph.rule_sets)
    )
    monkeypatch.setattr(nat_rules, "get_canonical_nat_rules", handler(query_page))
    monkeypatch.setattr(nat_rules, "get_nat_mapping_selection", handler(load_page))
    app = AppTest.from_string("""
import streamlit as st
from streamlit_app.components.canonical.nat_rules import select_canonical_rule, migration_rule_ids
snapshot_id = st.session_state.snapshot
selected = select_canonical_rule(snapshot_id, "picked", None)
st.text(str(selected[0].rule.id))
st.session_state.submitted = migration_rule_ids(snapshot_id, st.session_state.get("picked",set()))
""")
    app.session_state.snapshot = uuid4()
    app.run()
    assert not app.exception
    table = app.dataframe[0].value
    assert forward.proxy_arp_mode is not None
    assert not app.warning
    assert not any("Bidirectional" in caption.value for caption in app.caption)
    assert len(table) == 30
    assert table.iloc[-1]["", "NAT type"] == "Bidirectional"
    assert table.iloc[-1]["Rule", "Seq number"] == "2.30"
    assert any("1–30 of 32 rules" in node.value for node in app.caption)
    app.selectbox[-1].set_value(forward.id).run()
    assert app.text[0].value == str(forward.id)
    app.radio[0].set_value("Reverse").run()
    assert app.text[0].value == str(reverse.id)
    assert app.session_state.submitted == ()

    def select(indices):
        states = app._tree.get_widget_states()
        widget = states.widgets.add()
        widget.id = app.dataframe[0].proto.id
        widget.string_value = json.dumps(
            {"selection": {"rows": indices, "columns": [], "cells": []}}
        )
        app._run(states)
        assert not app.exception

    select([29])
    assert app.session_state.submitted == (forward.id, reverse.id)
    next(button for button in app.button if button.label == "Next").click().run()
    assert list(app.dataframe[0].value["Rule", "Seq number"]) == ["2.32", "2.33"]
    select([1])
    assert app.session_state.submitted == (forward.id, reverse.id, other.id)
    next(button for button in app.button if button.label == "Previous").click().run()
    select([])
    assert app.session_state.submitted == (other.id,)
