"""Browse and select canonical NAT rules for mapping."""

from uuid import UUID

import streamlit as st

from app.core.errors import AppError
from app.integrations.sdwan_csp_api.exceptions import SDWANCspHttpError
from app.modules.canonical.application.dto import CanonicalObjectDTO
from app.modules.canonical.domain.enums import ObjectKind
from app.modules.canonical.nat.application.dto import CanonicalNatRuleDetailDTO
from app.modules.canonical.nat.application.use_cases.get_nat_mapping_selection import (
    NatMappingSelection,
)
from app.modules.canonical.nat.domain.enums import (
    NatNormalizationStatus,
    NatOperandRole,
)
from app.modules.mapping.application.nat.scope import (
    CreateNatMappingScopeCommand,
)
from streamlit_app.components.canonical.migration_setup import render_migration_setup
from streamlit_app.components.canonical.nat_rules import (
    clear_rule_link,
    display_name,
    migration_rule_ids,
    nat_issues,
    packet_fields,
    render_conditions,
    render_rule_heading,
    render_rule_issues,
    select_canonical_rule,
    show_coverage,
)
from streamlit_app.components.canonical.object_values import object_value_summary
from streamlit_app.components.canonical.snapshots import MappedSourceSnapshot
from streamlit_app.components.trace.view_model import (
    CanonicalDeepLink,
    build_canonical_url,
    build_trace_url,
)
from streamlit_app.services.use_cases import get_create_nat_mapping_scope, run_async
from streamlit_app.session.context import get_context
from streamlit_app.views import mapped_rules

NAT_SELECTION_KEY = "canonical_nat_selected_ids"


def render_nat(
    selected: MappedSourceSnapshot, *, deep_link: CanonicalDeepLink | None
) -> None:
    snapshot = selected.canonical
    issues = nat_issues(snapshot.id)
    can_browse = show_coverage(snapshot, issues)
    if not can_browse and deep_link is None:
        return
    if deep_link:
        st.button(
            "Clear rule link", on_click=clear_rule_link, key="canonical_nat_clear"
        )
    inspected = select_canonical_rule(
        snapshot.id,
        linked_id=deep_link.canonical_id if deep_link else None,
        selection_key=NAT_SELECTION_KEY if can_browse else None,
    )
    if inspected is not None:
        detail, data = inspected
        render_rule_heading(detail)
        if detail.rule.reverse_of_rule_id:
            st.link_button(
                "Open forward rule",
                build_canonical_url(
                    source_snapshot_id=str(snapshot.source_snapshot_id),
                    canonical_snapshot_id=str(snapshot.id),
                    canonical_kind="nat_rule",
                    canonical_id=str(detail.rule.reverse_of_rule_id),
                ),
            )
        st.link_button(
            "Open rule in Trace",
            build_trace_url(
                source_snapshot_id=str(selected.source.id),
                canonical_snapshot_id=str(snapshot.id),
                canonical_kind="nat_rule",
                canonical_id=str(detail.rule.id),
            ),
            icon=":material/open_in_new:",
        )
        render_rule_issues(detail.rule, issues)
        if detail.rule.normalization_status != NatNormalizationStatus.UNRESOLVED:
            _render_inspector(detail, data)
    if can_browse:
        _render_migration_form(snapshot.id)


def _render_migration_form(snapshot_id: UUID) -> None:
    selected_ids: set[str] = st.session_state.get(NAT_SELECTION_KEY, set())
    st.caption(f"Selected for migration: {len(selected_ids)}")
    setup = render_migration_setup(
        key=f"canonical_nat_migration_{snapshot_id}",
        selected_count=len(selected_ids),
        nat=True,
    )
    if setup is None:
        return

    try:
        with st.spinner("Preparing NAT mapping..."):
            result = run_async(
                get_create_nat_mapping_scope().execute(
                    CreateNatMappingScopeCommand(
                        mapping_scope_title=setup.name,
                        canonical_snapshot_id=snapshot_id,
                        canonical_nat_rule_ids=migration_rule_ids(
                            snapshot_id, selected_ids
                        ),
                        csp_profile_id=setup.csp_profile_id,
                        vpc_id=setup.vpc_id,
                        sdwan_target_id=setup.target_id,
                        rules_priority=setup.priority,
                    )
                )
            )
    except (AppError, SDWANCspHttpError) as error:
        st.error(f"Could not prepare NAT mapping: {error}")
        return

    context = get_context()
    context.nat_mapping_scope_id = result.nat_mapping_scope_id
    context.mapping_scope_id = None
    st.session_state[mapped_rules.MAPPING_SCOPE_ID_KEY] = str(
        result.nat_mapping_scope_id
    )
    st.switch_page(mapped_rules.page())


def _render_inspector(
    detail: CanonicalNatRuleDetailDTO, data: NatMappingSelection
) -> None:
    overview, objects, service, conditions = st.tabs(
        ["Overview", "Objects", "Service", "NAT details"]
    )
    with overview:
        fields = packet_fields(detail, data.interface_zone_hints)
        original, translated = st.columns(2)
        for column, title, prefix in (
            (original, "Original packet", ""),
            (translated, "Translated packet", "Translated "),
        ):
            with column:
                st.markdown(f"**{title}**")
                for key, value in fields.items():
                    if key.startswith("Translated ") == bool(prefix):
                        st.caption(key.removeprefix(prefix).capitalize())
                        st.text(value)
        if len({row.clause_no for row in detail.operands}) > 1:
            st.info(
                "See NAT details for the combinations of fields that match this rule."
            )
    by_id = {obj.id: obj for obj in data.objects}
    with objects:
        for col, side, role in zip(
            st.columns(2),
            ("source", "destination"),
            (NatOperandRole.SRC_OBJECT, NatOperandRole.DST_OBJECT),
            strict=True,
        ):
            with col:
                st.markdown(f"**{side.title()}**")
                original_ids = [
                    row.target_object_id for row in detail.operands if row.role == role
                ]
                changes = [row for row in detail.translations if row.side == side]
                original_ids.extend(
                    row.original_address_object_id
                    for row in changes
                    if row.original_address_object_id
                )
                _object_cards(
                    "Original address",
                    original_ids,
                    by_id,
                    fields[f"{side.title()} address"],
                )
                _object_cards(
                    "Translated address",
                    [row.target_object_id for row in changes],
                    by_id,
                    fields[f"Translated {side} address"],
                )
    with service:
        _object_cards(
            "Original service",
            [
                row.target_object_id
                for row in detail.operands
                if row.role == NatOperandRole.SERVICE
            ],
            by_id,
            fields["Service"],
        )
        for side in ("source", "destination"):
            st.caption(f"Translated {side} port")
            st.text(fields[f"Translated {side} port"])
    with conditions:
        render_conditions(detail)


def _object_cards(
    title: str,
    ids: list[UUID | None],
    by_id: dict[UUID, CanonicalObjectDTO],
    fallback: str,
) -> None:
    st.caption(title)
    targets = dict.fromkeys(item for item in ids if item is not None)
    if not targets:
        st.text(fallback)
    for target in targets:
        obj = by_id.get(target)
        if obj is None:
            st.caption("Object unavailable")
            continue
        if obj.object_kind in (ObjectKind.ADDR_GROUP, ObjectKind.SERVICE_GROUP):
            members = sorted(
                (item for item in by_id.values() if target in item.parent_ids),
                key=lambda item: item.name,
            )
            with st.expander(f"Group · {obj.name}", expanded=True):
                st.markdown(f"**Members ({len(members)})**")
                for member in members:
                    st.text(
                        f"{member.name} · {display_name(member.object_kind)} · {object_value_summary(member)}"
                    )
        else:
            with st.container(border=True):
                st.text(obj.name)
                st.caption(f"{display_name(obj.object_kind)} · no nested members")
                st.code(object_value_summary(obj), language=None)
