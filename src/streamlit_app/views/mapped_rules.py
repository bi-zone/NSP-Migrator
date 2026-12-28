from uuid import UUID

import streamlit as st

from app.modules.mapping.application.get_mapping_scopes import (
    GetMappingScopesResult,
)
from app.modules.mapping.domain.entities import MappingScope
from app.modules.mapping.domain.nat_scope import NatMappingScope
from streamlit_app.components.mapped_rules.actions_toolbar import (
    render_bulk_actions_toolbar,
)
from streamlit_app.components.mapped_rules.cache import (
    load_cached_projection_state,
)
from streamlit_app.components.mapped_rules.mapping_details import (
    ensure_mapping_details_state,
    render_mapping_details,
)
from streamlit_app.components.mapped_rules.nat import render_nat_scope
from streamlit_app.components.mapped_rules.paired_tables import render_paired_tables
from streamlit_app.components.mapped_rules.utils import (
    SELECTED_MAPPED_RULE_ID_KEY,
    MappedRulesProjectionState,
)
from streamlit_app.services.use_cases import (
    get_mapping_scopes,
    get_nat_mapping_scope,
    run_async,
)
from streamlit_app.services.utils import short_id, str_id
from streamlit_app.session.context import get_context
from streamlit_app.views import execute_rules

MAPPING_SCOPE_ID_KEY = "mapping_scope_id"


def page():
    return st.Page(render, title="Mapped rules", icon="🧭", url_path="mapped-rules")


def render() -> None:
    context = get_context()
    scopes = _load_mapping_scopes()
    if not scopes:
        st.title("Mapped rules")
        if context.nat_mapping_scope_id is not None:
            st.info(
                "This NAT mapping scope has expired. Prepare it again in Canonical rules."
            )
        else:
            st.info("No mapping scopes found. Select rules in Canonical rules.")
        return

    scope = _render_mapping_scope_selector(scopes)
    if scope is None:
        if context.nat_mapping_scope_id and not any(
            item.id == context.nat_mapping_scope_id for item in scopes
        ):
            st.info(
                "This NAT mapping scope has expired. Prepare it again in Canonical rules."
            )
        return

    if isinstance(scope, NatMappingScope):
        context.nat_mapping_scope_id = scope.id
        context.mapping_scope_id = None
        if st.button("Continue to Execute"):
            st.switch_page(execute_rules.page())
        render_nat_scope(scope)
    else:
        context.nat_mapping_scope_id = None
        context.mapping_scope_id = scope.id
        _render_fw(scope.id)


def _render_fw(mapping_scope_id: UUID) -> None:
    st.caption(
        "Left table is canonical truth for mapped rules in the current mapping scope. "
        "Right table is SD-WAN mapping result. Use Manual object mapping to finish "
        "entity matching."
    )
    st.session_state.setdefault(SELECTED_MAPPED_RULE_ID_KEY, None)
    ensure_mapping_details_state()

    try:
        state: MappedRulesProjectionState = _load_projection_state(mapping_scope_id)
    except Exception as error:
        st.error(f"Failed to load mapped rules projection: {error}")
        with st.expander("Error details"):
            st.exception(error)
        return

    if state.unmatched_rules_count > 0:
        st.warning(
            f"{state.unmatched_rules_count} rules of mapping scope need manual fixing."
        )
    else:
        st.success("All rules of mapping scope are clear - approved for execute!")

    render_bulk_actions_toolbar(state)
    render_paired_tables(state)
    render_mapping_details(state)


def _load_mapping_scopes() -> list[MappingScope]:
    with st.spinner("Loading mapping scopes..."):
        fw: GetMappingScopesResult = run_async(get_mapping_scopes().execute())
        nat = run_async(get_nat_mapping_scope().list_recent())
    return sorted(
        [*fw.mapping_scopes, *nat], key=lambda scope: scope.created_at, reverse=True
    )


def _scope_kind(scope: MappingScope) -> str:
    return "NAT" if isinstance(scope, NatMappingScope) else "FW"


def _render_mapping_scope_selector(scopes: list[MappingScope]) -> MappingScope | None:
    options = {str_id(scope.id): scope for scope in scopes}
    context = get_context()
    initial_id = context.nat_mapping_scope_id or context.mapping_scope_id
    saved_id = st.session_state.get(MAPPING_SCOPE_ID_KEY)
    if saved_id not in options:
        st.session_state[MAPPING_SCOPE_ID_KEY] = (
            str(initial_id) if initial_id and str(initial_id) in options else None
        )

    label = st.empty()

    def format_option(option_id: str) -> str:
        scope = options[option_id]
        created = scope.created_at.strftime("%Y-%m-%d %H:%M:%S")
        return (
            f"{_scope_kind(scope)} · {scope.title} | {short_id(scope.id)} | {created}"
        )

    selected_id = st.selectbox(
        "Mapping scope",
        options=list(options),
        index=None,
        key=MAPPING_SCOPE_ID_KEY,
        format_func=format_option,
    )
    scope = options.get(selected_id) if selected_id is not None else None
    label.title(f"Mapped rules · {_scope_kind(scope)}" if scope else "Mapped rules")
    return scope


def _load_projection_state(mapping_scope_id: UUID) -> MappedRulesProjectionState:
    state = load_cached_projection_state(mapping_scope_id)

    if not state.mapped_rules:
        st.error(
            f"No provided rules for mapping scope {str_id(state.mapping_scope_id)}"
        )

    return state
