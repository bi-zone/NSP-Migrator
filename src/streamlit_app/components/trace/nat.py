"""Inspect the source evidence of one canonical NAT rule."""

from collections import defaultdict
from collections.abc import Callable
from uuid import UUID

import streamlit as st

from app.modules.canonical.application.dto import (
    CanonicalIssueDTO,
    CanonicalSnapshotDTO,
)
from app.modules.canonical.nat.application.dto import CanonicalNatRuleDetailDTO
from app.modules.canonical.nat.domain.enums import (
    NatNormalizationStatus,
    NatOperandOperator,
)
from app.modules.trace.application.dto import (
    GetTraceForCanonicalSnapshotQuery,
    TraceRecordDTO,
)
from app.modules.trace.domain.enums import TraceCanonicalKind
from streamlit_app.components.canonical.nat_rules import (
    display_name,
    match_summary,
    nat_issues,
    operand_label,
    operand_value,
    render_rule_heading,
    render_rule_issues,
    render_rule_parameters,
    select_nat_rule,
    show_coverage,
    translation_options,
    translation_summary,
)
from streamlit_app.components.trace.view_model import (
    build_canonical_url,
    build_trace_url,
    source_excerpt,
)
from streamlit_app.services.use_cases import get_trace_for_canonical_snapshot, run_async

NAT_KINDS = (
    TraceCanonicalKind.NAT_RULE,
    TraceCanonicalKind.NAT_RULE_OPERAND,
    TraceCanonicalKind.NAT_TRANSLATION,
)
_COMMAND_ROLES = {"forward", "reverse"}
_SEGMENT_LABELS = {
    "real_source": "Real source address",
    "mapped_source": "Mapped source address",
    "real_destination": "Real destination address",
    "mapped_destination": "Mapped destination address",
    "service_before": "Original service",
    "service_after": "Mapped service",
    "pat_pool": "PAT pool",
    "source_mode": "Source NAT mode",
    "interface_fallback": "Fallback interface",
    "pat_setting": "Global PAT setting",
}


@st.cache_data(ttl=30, show_spinner=False)
def _evidence(snapshot_id: UUID, entity_ids: tuple[UUID, ...]) -> list[TraceRecordDTO]:
    return run_async(
        get_trace_for_canonical_snapshot().execute(
            GetTraceForCanonicalSnapshotQuery(
                canonical_snapshot_id=snapshot_id,
                canonical_kinds=NAT_KINDS,
                entity_ids=entity_ids,
                limit=None,
            )
        )
    )


def _line_label(start: int, end: int) -> str:
    return f"Line {start}" if start == end else f"Lines {start}–{end}"


def _fragment(record: TraceRecordDTO) -> str:
    return record.source_fragment or ""


def _segment_rows(records: list[TraceRecordDTO]) -> list[dict[str, str]]:
    return [
        {
            "Line": _line_label(record.source_line_start, record.source_line_end),
            "Segment": _SEGMENT_LABELS.get(role, display_name(role)),
            "Source text": _fragment(record),
            "Derivation": record.note or "",
        }
        for record in records
        if (role := record.canonical_role)
    ]


def _per_field_text(records: list[TraceRecordDTO]) -> str:
    return "\n".join(
        f"{item['Line']} · {item['Segment']} · {item['Source text']}"
        + (f" ({item['Derivation']})" if item["Derivation"] else "")
        for item in _segment_rows(records)
    )


def _show_command(record: TraceRecordDTO, raw_text: str) -> None:
    lines = source_excerpt(
        raw_text, line_start=record.source_line_start, line_end=record.source_line_end
    )
    st.caption(_line_label(record.source_line_start, record.source_line_end))
    excerpt = "\n".join(str(line["text"]) for line in lines)
    st.code(excerpt or _fragment(record), language=None)


def _show_fields(
    detail: CanonicalNatRuleDetailDTO, evidence: dict[UUID, list[TraceRecordDTO]]
) -> None:
    st.markdown("**Match conditions**")
    if detail.operands:
        for row in detail.operands:
            with st.container(border=True):
                operator = (
                    " · Not in" if row.operator == NatOperandOperator.NOT_IN else ""
                )
                st.text(
                    f"Clause {row.clause_no} · {operand_label(row.role)}{operator} · {operand_value(row)}"
                )
                fragments = _per_field_text(evidence[row.id])
                if fragments:
                    st.text(fragments)
    else:
        st.write(match_summary(detail.rule, detail.operands))
    st.markdown("**Translations**")
    if not detail.translations:
        st.write("Addresses and ports are preserved.")
    for item in detail.translations:
        with st.container(border=True):
            st.text(
                f"{display_name(item.side)} {item.position} · {translation_summary(item)}"
            )
            options = translation_options(item)
            if options:
                st.caption(options)
            fragments = _per_field_text(evidence[item.id])
            if fragments:
                st.text(fragments)
    render_rule_parameters(detail)


def _show_definitions(records: list[TraceRecordDTO]) -> None:
    if not records:
        return
    with st.expander(f"Source definitions ({len(records)})"):
        for record in records:
            location = _line_label(record.source_line_start, record.source_line_end)
            st.caption(f"{location} · {record.note}" if record.note else location)
            st.code(_fragment(record), language=None)


def render(
    snapshot: CanonicalSnapshotDTO,
    *,
    linked_id: UUID | None,
    load_source_text: Callable[[UUID], str],
) -> None:
    issues = nat_issues(snapshot.id)
    can_browse = show_coverage(snapshot, issues)
    _show_issue_source(snapshot, issues, load_source_text)
    if not can_browse and linked_id is None:
        return
    detail = select_nat_rule(snapshot, state_prefix="trace_nat", linked_id=linked_id)
    if detail is None:
        return
    _render_inspector(snapshot, detail, load_source_text)
    render_rule_issues(detail.rule, issues)


def _show_issue_source(
    snapshot: CanonicalSnapshotDTO,
    issues: list[CanonicalIssueDTO],
    load_source_text: Callable[[UUID], str],
) -> None:
    located = [issue for issue in issues if issue.source_line_start]
    if not located:
        return
    stored = run_async(
        get_trace_for_canonical_snapshot().execute(
            GetTraceForCanonicalSnapshotQuery(
                canonical_snapshot_id=snapshot.id,
                canonical_kind=TraceCanonicalKind.ISSUE,
                entity_ids=tuple(issue.id for issue in located),
                limit=None,
            )
        )
    )
    if stored:
        with st.expander("Source of NAT diagnostics"):
            raw = load_source_text(snapshot.source_snapshot_id)
            for record in stored:
                _show_command(record, raw)


def _render_inspector(
    snapshot: CanonicalSnapshotDTO,
    detail: CanonicalNatRuleDetailDTO,
    load_source_text: Callable[[UUID], str],
) -> None:
    rule = detail.rule
    render_rule_heading(detail)
    link = {
        "source_snapshot_id": str(snapshot.source_snapshot_id),
        "canonical_snapshot_id": str(snapshot.id),
        "canonical_kind": "nat_rule",
    }
    left, right = st.columns(2)
    with left:
        st.link_button(
            "Open rule in Canonical",
            build_canonical_url(**link, canonical_id=str(rule.id)),
        )
    if rule.reverse_of_rule_id:
        with right:
            st.link_button(
                "Inspect forward rule",
                build_trace_url(**link, canonical_id=str(rule.reverse_of_rule_id)),
            )
    entity_ids = (
        rule.id,
        *(row.id for row in detail.operands),
        *(row.id for row in detail.translations),
    )
    evidence: dict[UUID, list[TraceRecordDTO]] = defaultdict(list)
    for record in _evidence(snapshot.id, entity_ids):
        evidence[record.canonical_id].append(record)

    records = evidence[rule.id]
    commands = [row for row in records if row.canonical_role in _COMMAND_ROLES]
    st.markdown("**Original ASA command**")
    if commands:
        raw = load_source_text(snapshot.source_snapshot_id)
        for record in commands:
            _show_command(record, raw)
    else:
        st.info("No source command was stored for this rule.")
    if not any(row not in commands for row in records) and len(evidence) == 1:
        st.caption(
            "This snapshot has no saved field-level evidence. Map the source configuration again to generate it."
        )
    segments = [
        row
        for row in records
        if row.canonical_role not in _COMMAND_ROLES | {"definition"}
    ]
    if segments:
        with st.expander("Command segments and rule options", expanded=True):
            st.dataframe(_segment_rows(segments), hide_index=True, width="stretch")
    if rule.normalization_status == NatNormalizationStatus.RESOLVED:
        _show_fields(detail, evidence)
    _show_definitions([row for row in records if row.canonical_role == "definition"])
