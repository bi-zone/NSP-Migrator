from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from streamlit.testing.v1 import AppTest

from app.modules.mapping.application.nat.edit_ports import SetNatRulePatPorts
from streamlit_app.components.mapped_rules import nat


def test_nat_ports_form_applies_range_and_blank(monkeypatch):
    scope_id, rule_id = uuid4(), uuid4()
    execute = AsyncMock()
    monkeypatch.setattr(
        nat, "get_edit_nat_rule_mapping", lambda: SimpleNamespace(execute=execute)
    )
    app = AppTest.from_string(
        f"""
from types import SimpleNamespace
from uuid import UUID
from streamlit_app.components.mapped_rules.nat import _render_pat_ports_form

scope = SimpleNamespace(id=UUID("{scope_id}"))
rule = SimpleNamespace(id=UUID("{rule_id}"))
_render_pat_ports_form(scope, SimpleNamespace(source=SimpleNamespace(rule=rule), snat_ports=None))
"""
    ).run()
    assert not app.exception
    assert app.text_input[0].value == ""
    assert app.button[0].label == "Apply"
    app.text_input[0].set_value("5800-6000")
    app.button[0].click().run()
    assert not app.exception
    execute.assert_awaited_once_with(SetNatRulePatPorts(scope_id, rule_id, "5800-6000"))

    app.text_input[0].set_value("")
    app.button[0].click().run()
    assert not app.exception
    assert execute.await_args.args == (SetNatRulePatPorts(scope_id, rule_id, ""),)
