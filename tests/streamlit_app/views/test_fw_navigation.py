from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from streamlit.testing.v1 import AppTest

from app.integrations.sdwan_csp_api.exceptions import SDWANCspHttpError
from app.modules.mapping.domain.enums import MappingScopeRulesPriority
from streamlit_app.session.context import SessionContext
from streamlit_app.views import canonical_rules, execute_rules, mapped_rules


def test_new_fw_mapping_opens_mapped_rules_with_the_new_scope(monkeypatch):
    scope_id = uuid4()
    context = SessionContext(
        canonical_snapshot_id=uuid4(),
        mapping_scope_id=uuid4(),
        nat_mapping_scope_id=uuid4(),
        execute_plan_id=uuid4(),
    )
    session_state = {
        mapped_rules.MAPPING_SCOPE_ID_KEY: str(context.nat_mapping_scope_id)
    }
    switch_page = Mock()
    monkeypatch.setattr(
        canonical_rules,
        "st",
        SimpleNamespace(
            session_state=session_state,
            switch_page=switch_page,
            success=Mock(),
            spinner=Mock(return_value=nullcontext()),
        ),
    )
    target_page = object()
    monkeypatch.setattr(mapped_rules, "page", lambda: target_page)
    monkeypatch.setattr(execute_rules, "page", lambda: object())
    monkeypatch.setattr(
        canonical_rules,
        "render_migration_setup",
        lambda **_: SimpleNamespace(
            name="FW mapping",
            csp_profile_id=uuid4(),
            vpc_id="test-vpc",
            target_id="test-device",
            priority=MappingScopeRulesPriority.LOCAL,
        ),
    )
    monkeypatch.setattr(
        canonical_rules,
        "get_map_canonical_to_sdwan",
        lambda: SimpleNamespace(
            execute=AsyncMock(
                return_value=SimpleNamespace(
                    mapping_scope_id=scope_id, mapped_rules_count=1
                )
            )
        ),
    )

    canonical_rules._render_migration_form(context, {str(uuid4())})

    switch_page.assert_called_once_with(target_page)
    assert context.mapping_scope_id == scope_id
    assert context.nat_mapping_scope_id is None
    assert context.execute_plan_id is None
    assert session_state[mapped_rules.MAPPING_SCOPE_ID_KEY] == str(scope_id)


def test_failed_prepare_shows_error_and_can_retry(monkeypatch):
    prepare = AsyncMock(side_effect=SDWANCspHttpError("CSP returned HTTP 404"))
    monkeypatch.setattr(
        execute_rules,
        "get_prepare_execute_plan",
        lambda: SimpleNamespace(execute=prepare),
    )
    warning = Mock()
    monkeypatch.setattr(execute_rules, "logger", SimpleNamespace(warning=warning))
    scope_id = uuid4()
    app = AppTest.from_string(
        f"""
from uuid import UUID
from streamlit_app.session.context import get_context
from streamlit_app.views.execute_rules import render

get_context().mapping_scope_id = UUID("{scope_id}")
render()
"""
    ).run()

    app.button[0].click().run()

    assert not app.exception
    assert "HTTP 404" in app.error[0].value
    assert app.button[0].label == "Prepare execute plan"
    assert not app.button[0].disabled
    assert warning.call_count == 1
    message = warning.call_args.args[0] % warning.call_args.args[1:]
    assert "[FW-PREPARE-DEBUG]" in message
    assert f"scope_id={scope_id}" in message
    app.button[0].click().run()
    assert prepare.await_count == 2
