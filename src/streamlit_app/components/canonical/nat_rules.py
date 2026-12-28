"""Shared NAT rule selection and packet summaries for Canonical and Trace."""

from collections.abc import Sequence
from uuid import UUID

import streamlit as st

from app.core.querying import Pagination
from app.modules.canonical.application.dto import (
    CanonicalIssueDTO,
    CanonicalSnapshotDTO,
)
from app.modules.canonical.application.nat_queries import (
    GetCanonicalNatRuleQuery,
    GetCanonicalNatRuleSetsQuery,
    GetCanonicalNatRulesQuery,
    GetCanonicalNatStagesQuery,
)
from app.modules.canonical.application.use_cases.get_canonical_issues import (
    GetCanonicalIssuesQuery,
)
from app.modules.canonical.domain.enums import NatCoverageStatus
from app.modules.canonical.domain.exceptions import CanonicalModuleNotFoundError
from app.modules.canonical.nat.application.dto import (
    CanonicalNatRuleDetailDTO,
    CanonicalNatRuleDTO,
    CanonicalNatRuleOperandDTO,
    CanonicalNatRuleOperandHydratedDTO,
    CanonicalNatTranslationDTO,
    CanonicalNatTranslationHydratedDTO,
)
from app.modules.canonical.nat.application.use_cases.get_nat_mapping_selection import (
    NatMappingSelection,
)
from app.modules.canonical.nat.domain.enums import (
    NatAction,
    NatAddressMode,
    NatAddressSource,
    NatMatchMode,
    NatNormalizationStatus,
    NatOperandOperator,
    NatOperandRole,
    NatPortMode,
    NatTranslationTrigger,
)
from app.modules.canonical.nat.ports.rule_repository import CanonicalNatRuleFilters
from app.modules.mapping.application.nat.bidirectional import (
    can_combine_bidirectional,
)
from streamlit_app.components.canonical.rule_selection import (
    dataframe_selection_state,
    merge_visible_page_selection,
    row_indices_for_selected_ids,
    selected_ids_from_row_indices,
    visible_rows_token,
)
from streamlit_app.components.canonical.snapshots import (
    MappedSourceSnapshot,
    load_linked_snapshot,
    render_source_snapshot_selector,
)
from streamlit_app.components.nat_table import nat_table, pinned_rule_columns
from streamlit_app.components.trace.view_model import (
    CanonicalDeepLink,
    TraceDeepLink,
)
from streamlit_app.services.use_cases import (
    get_canonical_issues,
    get_canonical_nat_rule,
    get_canonical_nat_rule_sets,
    get_canonical_nat_rules,
    get_canonical_nat_stages,
    get_nat_mapping_selection,
    run_async,
)

PAGE_SIZE = 30
_STAGE_NAMES = {
    "asa:1": "1 · Manual NAT (before auto)",
    "asa:2": "2 · Object NAT (auto)",
    "asa:3": "3 · Manual NAT (after auto)",
}
_FIELD_LABELS = {
    NatOperandRole.SRC_OBJECT: "Source address",
    NatOperandRole.DST_OBJECT: "Destination address",
    NatOperandRole.SRC_INTERFACE_ADDRESS: "Source interface address",
    NatOperandRole.DST_INTERFACE_ADDRESS: "Destination interface address",
    NatOperandRole.SRC_PORT: "Source port",
    NatOperandRole.DST_PORT: "Destination port",
    NatOperandRole.INGRESS_INTERFACE: "Incoming interface",
    NatOperandRole.ROUTED_EGRESS_INTERFACE: "Routed outgoing interface",
    NatOperandRole.IP_VERSION: "IP version",
}
_PROTOCOL_NAMES = {1: "ICMP", 6: "TCP", 17: "UDP", 58: "ICMPv6", 132: "SCTP"}


def display_name(value: str) -> str:
    return value.replace("_", " ").capitalize()


def clear_rule_link() -> None:
    for param in (
        "source_snapshot_id",
        "canonical_snapshot_id",
        "canonical_kind",
        "canonical_id",
        "context_rule_id",
    ):
        if param in st.query_params:
            del st.query_params[param]


def select_nat_snapshot(
    snapshots: list[MappedSourceSnapshot],
    deep_link: TraceDeepLink | CanonicalDeepLink | None,
    *,
    state_prefix: str,
    label: str,
) -> MappedSourceSnapshot | None:
    linked = None
    if deep_link:
        linked = load_linked_snapshot(
            snapshots, deep_link.source_snapshot_id, deep_link.canonical_snapshot_id
        )
        if linked is None:
            st.warning(
                "The configuration or canonical snapshot in this link is unavailable."
            )
        st.button(
            "Clear rule link",
            key=f"{state_prefix}_clear_nat_link",
            on_click=clear_rule_link,
        )
        if linked is None:
            return None
    if not snapshots and linked is None:
        st.info("No canonical snapshots yet. Upload and map a configuration first.")
        return None
    return render_source_snapshot_selector(
        snapshots,
        linked_snapshot=linked,
        state_prefix=state_prefix,
        label=label,
    )


def nat_issues(snapshot_id: UUID) -> list[CanonicalIssueDTO]:
    result = run_async(
        get_canonical_issues().execute(GetCanonicalIssuesQuery(snapshot_id))
    )
    return [issue for issue in result.issues if issue.entity_type == "nat_rule"]


def show_coverage(
    snapshot: CanonicalSnapshotDTO, issues: list[CanonicalIssueDTO]
) -> bool:
    coverage = snapshot.nat_coverage_status
    if coverage is None:
        st.info("NAT was not analyzed in this snapshot.")
        return False
    if coverage == NatCoverageStatus.UNSUPPORTED:
        st.warning("NAT syntax in this configuration is unsupported.")
    if coverage == NatCoverageStatus.PARTIAL:
        st.warning(
            "NAT analysis is partial. Review the diagnostics for skipped or unresolved commands."
        )
    if issues:
        with st.expander(
            "NAT diagnostics", expanded=coverage == NatCoverageStatus.UNSUPPORTED
        ):
            st.dataframe(
                [
                    {"Line": issue.source_line_start, "Problem": issue.message}
                    for issue in issues
                ],
                hide_index=True,
                width="stretch",
            )
    return coverage != NatCoverageStatus.UNSUPPORTED


def _choose_filters(
    prefix: str,
    stages: dict[UUID, str],
) -> CanonicalNatRuleFilters:
    first, second, third, fourth = st.columns(4)
    with first:
        stage_id = st.selectbox(
            "Stage",
            [None, *stages],
            key=f"{prefix}_stage",
            format_func=lambda item: stages[item] if item else "All stages",
        )
    with second:
        action = st.selectbox(
            "Action",
            [None, *NatAction],
            key=f"{prefix}_action",
            format_func=lambda item: display_name(item) if item else "All actions",
        )
    with third:
        enabled = st.selectbox(
            "Activity",
            [None, True, False],
            key=f"{prefix}_enabled",
            format_func=lambda item: {
                None: "All rules",
                True: "Enabled",
                False: "Disabled",
            }[item],
        )
    with fourth:
        status = st.selectbox(
            "Analysis",
            [None, *NatNormalizationStatus],
            key=f"{prefix}_status",
            format_func=lambda item: display_name(item) if item else "Any status",
        )
    return CanonicalNatRuleFilters(
        stage_id=stage_id,
        action=action,
        enabled=enabled,
        normalization_status=status,
    )


def _change_page(page_key: str, step: int) -> None:
    st.session_state[page_key] += step


def _pagination(page_key: str, page: int, total: int) -> None:
    offset = page * PAGE_SIZE
    left, middle, right = st.columns([1, 2, 1])
    with left:
        if total > PAGE_SIZE:
            st.button(
                "Previous",
                key=f"{page_key}_previous",
                disabled=page == 0,
                on_click=_change_page,
                args=(page_key, -1),
            )
    with middle:
        st.caption(f"{offset + 1}–{min(offset + PAGE_SIZE, total)} of {total} rules")
    with right:
        if total > PAGE_SIZE:
            st.button(
                "Next",
                key=f"{page_key}_next",
                disabled=offset + PAGE_SIZE >= total,
                on_click=_change_page,
                args=(page_key, 1),
            )


def select_nat_rule(
    snapshot: CanonicalSnapshotDTO,
    *,
    state_prefix: str,
    linked_id: UUID | None,
) -> CanonicalNatRuleDetailDTO | None:
    rule_id = linked_id
    if rule_id is None:
        rule_id, _ = _select_list_row(snapshot.id, state_prefix, None)
    if rule_id is None:
        return None
    try:
        return run_async(
            get_canonical_nat_rule().execute(
                GetCanonicalNatRuleQuery(snapshot.id, rule_id)
            )
        )
    except CanonicalModuleNotFoundError:
        st.warning("This NAT rule is unavailable in the selected snapshot.")
        return None


@st.cache_data(ttl=30, max_entries=16, show_spinner=False)
def _load_nat_page(snapshot_id: UUID, ids: tuple[UUID, ...]) -> NatMappingSelection:
    return run_async(get_nat_mapping_selection().execute(snapshot_id, ids))


@st.cache_data(ttl=300, max_entries=32, show_spinner=False)
def _canonical_rows(
    snapshot_id: UUID, filters: CanonicalNatRuleFilters
) -> dict[UUID, UUID | None]:
    """Group before pagination. Cache only ordered row IDs and their partners."""
    details: dict[UUID, CanonicalNatRuleDetailDTO] = {}
    offset = 0
    while True:
        result = run_async(
            get_canonical_nat_rules().execute(
                GetCanonicalNatRulesQuery(
                    canonical_snapshot_id=snapshot_id,
                    filters=filters,
                    pagination=Pagination(limit=500, offset=offset),
                    hydrate_targets=True,
                )
            )
        )
        for rule in result.rules:
            details[rule.id] = CanonicalNatRuleDetailDTO(
                rule, rule.operands, rule.translations
            )
        offset += len(result.rules)
        if not result.rules or offset >= result.pagination.total:
            break

    rows: dict[UUID, UUID | None] = dict.fromkeys(details)
    for reverse in details.values():
        origin = reverse.rule.reverse_of_rule_id
        if origin is None or origin not in details:
            continue
        forward = details[origin]
        if can_combine_bidirectional(forward, reverse):
            rows[origin] = reverse.rule.id
            del rows[reverse.rule.id]
    return rows


def migration_rule_ids(snapshot_id: UUID, selected: set[str]) -> tuple[UUID, ...]:
    """Expand selected rows even when the current filter hides them."""
    rows = _canonical_rows(snapshot_id, CanonicalNatRuleFilters())
    return tuple(
        rule_id
        for primary, partner in rows.items()
        if str(primary) in selected
        for rule_id in (primary, partner)
        if rule_id is not None
    )


def select_canonical_rule(
    snapshot_id: UUID, selection_key: str | None, linked_id: UUID | None
) -> tuple[CanonicalNatRuleDetailDTO, NatMappingSelection] | None:
    rule_id, data = (
        _select_list_row(
            snapshot_id, "canonical_nat", selection_key, linked_id=linked_id
        )
        if selection_key
        else (None, None)
    )
    if linked_id is not None and (
        data is None or all(item.rule.id != linked_id for item in data.rules)
    ):
        rule_id = linked_id
        data = _load_nat_page(snapshot_id, (linked_id,))
    if rule_id is None or data is None:
        return None
    for detail in data.rules:
        if detail.rule.id == rule_id:
            return detail, data
    st.warning("This NAT rule is unavailable in the selected snapshot.")
    return None


def _select_list_row(
    snapshot_id: UUID,
    state_prefix: str,
    selection_key: str | None,
    *,
    linked_id: UUID | None = None,
) -> tuple[UUID | None, NatMappingSelection | None]:
    prefix = f"{state_prefix}_{snapshot_id}"
    stages = run_async(
        get_canonical_nat_stages().execute(GetCanonicalNatStagesQuery(snapshot_id))
    )
    rule_sets = run_async(
        get_canonical_nat_rule_sets().execute(GetCanonicalNatRuleSetsQuery(snapshot_id))
    )
    stage_names = {
        stage.id: _STAGE_NAMES.get(stage.stage_key, stage.stage_key) for stage in stages
    }
    sets_by_id = {item.id: stage_names[item.stage_id] for item in rule_sets}
    filters = _choose_filters(prefix, stage_names)
    signature = (
        filters.stage_id,
        filters.action,
        filters.enabled,
        filters.normalization_status,
    )
    page_key = f"{prefix}_page"
    signature_key = f"{prefix}_filter_signature"
    if st.session_state.get(signature_key) != signature:
        st.session_state[signature_key] = signature
        st.session_state[page_key] = 0
    page = st.session_state[page_key]
    if selection_key is not None:
        groups = _canonical_rows(snapshot_id, filters)
        total = len(groups)
    else:
        result = run_async(
            get_canonical_nat_rules().execute(
                GetCanonicalNatRulesQuery(
                    canonical_snapshot_id=snapshot_id,
                    filters=filters,
                    pagination=Pagination(limit=PAGE_SIZE, offset=page * PAGE_SIZE),
                    hydrate_targets=True,
                )
            )
        )
        total = result.pagination.total
    if not total:
        st.info(
            "No NAT rules were saved for this snapshot."
            if signature == (None,) * 4
            else "No NAT rules match the selected filters."
        )
        return None, None
    if page * PAGE_SIZE >= total:
        st.session_state[page_key] = (total - 1) // PAGE_SIZE
        st.rerun()
        return None, None
    if selection_key is None:
        rows = [
            {
                "Stage": sets_by_id[rule.rule_set_id],
                "Order": rule.position,
                "Rule": rule.name,
                "Direction": direction(rule),
                "Matches": match_summary(rule, rule.operands),
                "Source rewrite": _side_summary(rule, rule.translations, "source"),
                "Destination rewrite": _side_summary(
                    rule, rule.translations, "destination"
                ),
                "Status": rule_status(rule),
            }
            for rule in result.rules
        ]
        st.caption("Select a row to inspect the rule.")
        selected = st.dataframe(
            rows,
            hide_index=True,
            width="stretch",
            key=f"{prefix}_table_{page}_{signature}",
            selection_mode="single-row",
            on_select="rerun",
        )
        indices = selected.selection.rows
        _pagination(page_key, page, total)
        return result.rules[indices[0] if indices else 0].id, None

    stage_positions = {stage.id: stage.position for stage in stages}
    return _render_canonical_page(
        snapshot_id,
        groups,
        {item.id: stage_positions[item.stage_id] for item in rule_sets},
        prefix,
        selection_key,
        page,
        linked_id,
    )


def _render_canonical_page(
    snapshot_id: UUID,
    groups: dict[UUID, UUID | None],
    set_positions: dict[UUID, int],
    prefix: str,
    selection_key: str,
    page: int,
    linked_id: UUID | None,
) -> tuple[UUID | None, NatMappingSelection | None]:
    primary_ids = list(groups)[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]
    ids = tuple(
        item
        for primary in primary_ids
        for item in (primary, groups[primary])
        if item is not None
    )
    data = _load_nat_page(snapshot_id, ids)
    details = {item.rule.id: item for item in data.rules}
    if any(item not in details for item in ids):
        st.warning("Some NAT rules are no longer available. Reload the snapshot.")
        return None, None
    rules = [details[primary].rule for primary in primary_ids]
    packet_rows: list[dict[str, object]] = [
        {
            "Seq number": f"{set_positions[rule.rule_set_id]}.{rule.position}",
            "Name": rule.name,
            "Status": rule_status(rule),
            **_nat_columns(details[rule.id]),
            **packet_fields(details[rule.id], data.interface_zone_hints),
            **({"NAT type": "Bidirectional"} if groups[rule.id] else {}),
            "Description": rule.description or "",
        }
        for rule in rules
    ]
    table = nat_table(packet_rows)
    st.caption(
        "В номере 1.2 число до точки (1) — этап NAT (Stage), после точки (2) — позиция правила на этом этапе (Order). "
        "Отметьте правила для миграции."
    )
    page_rule_ids = [str(rule.id) for rule in rules]
    table_key = f"{prefix}_table_{page}_{visible_rows_token(page_rule_ids)}"

    def remember_selection() -> None:
        selected_ids = st.session_state.get(selection_key, set())
        visible_ids = selected_ids_from_row_indices(
            page_rule_ids, st.session_state[table_key]["selection"]["rows"]
        )
        st.session_state[selection_key] = merge_visible_page_selection(
            selected_ids, page_rule_ids, visible_ids
        )

    indices = row_indices_for_selected_ids(
        page_rule_ids, st.session_state.get(selection_key, set())
    )
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        key=table_key,
        column_config=pinned_rule_columns(),
        selection_mode="multi-row",
        selection_default=dataframe_selection_state(indices),
        on_select=remember_selection,
    )
    _pagination(f"{prefix}_page", page, len(groups))
    if linked_id is not None:
        return linked_id, data
    labels = {
        rule.id: f"{row['Seq number']} · {rule.name} · {'Bidirectional' if groups[rule.id] else direction(rule)}"
        for rule, row in zip(rules, packet_rows, strict=True)
    }
    inspected = st.selectbox(
        "Rule on this page",
        list(labels),
        format_func=labels.__getitem__,
        key=f"{table_key}_inspect",
    )
    if inspected is not None and (partner := groups[inspected]) is not None:
        side = st.radio(
            "Direction",
            ["Forward", "Reverse"],
            horizontal=True,
            key=f"{prefix}_direction_{inspected}",
        )
        if side == "Reverse":
            return partner, data
    return inspected, data


def direction(rule: CanonicalNatRuleDTO) -> str:
    return "Reverse" if rule.reverse_of_rule_id else "Forward"


def rule_status(rule: CanonicalNatRuleDTO) -> str:
    if rule.normalization_status == NatNormalizationStatus.UNRESOLVED:
        return "Unresolved" if rule.enabled else "Unresolved · Disabled"
    return "Enabled" if rule.enabled else "Disabled"


def match_summary(
    rule: CanonicalNatRuleDTO, operands: Sequence[CanonicalNatRuleOperandDTO]
) -> str:
    if rule.normalization_status == NatNormalizationStatus.UNRESOLVED:
        return "Unresolved"
    if not operands:
        return "Any packet" if rule.match_mode == NatMatchMode.ALL else "Unavailable"
    clauses = _group_conditions(operands)
    return " OR ".join(
        " · ".join(
            f"{operand_label(role)} {'not in ' if operator == NatOperandOperator.NOT_IN else ''}"
            + ", ".join(values)
            for (role, operator), values in clause.items()
        )
        for clause in clauses.values()
    )


def _group_conditions(
    operands: Sequence[CanonicalNatRuleOperandDTO],
) -> dict[int, dict[tuple[NatOperandRole, NatOperandOperator], list[str]]]:
    clauses: dict[int, dict[tuple[NatOperandRole, NatOperandOperator], list[str]]] = {}
    for row in operands:
        clause = clauses.setdefault(row.clause_no, {})
        clause.setdefault((row.role, row.operator), []).append(operand_value(row))
    return clauses


def operand_label(role: NatOperandRole) -> str:
    return _FIELD_LABELS.get(role, display_name(role))


def operand_value(operand: CanonicalNatRuleOperandDTO) -> str:
    if isinstance(operand, CanonicalNatRuleOperandHydratedDTO):
        if operand.target_interface is not None:
            return _interface_label(
                operand.target_interface.name, operand.interface_ip_version
            )
        target = operand.target_object or operand.target_zone
        if target is not None:
            return target.name
    if operand.protocol_number is not None:
        return _PROTOCOL_NAMES.get(
            operand.protocol_number, str(operand.protocol_number)
        )
    if operand.ip_version is not None:
        return f"IPv{operand.ip_version}"
    if operand.port_from is not None:
        return _port_range(operand.port_from, operand.port_to)
    return "Unavailable"


def _side_summary(
    rule: CanonicalNatRuleDTO,
    rows: Sequence[CanonicalNatTranslationDTO],
    side: str,
) -> str:
    if rule.normalization_status == NatNormalizationStatus.UNRESOLVED:
        return "Unresolved"
    return (
        " · ".join(translation_summary(row) for row in rows if row.side == side)
        or "Unchanged"
    )


def translation_summary(row: CanonicalNatTranslationDTO) -> str:
    parts = []
    if row.address_mode != NatAddressMode.PRESERVE:
        target = _address_target(row)
        original = (
            row.original_address_object
            if isinstance(row, CanonicalNatTranslationHydratedDTO)
            else None
        )
        change = f"{original.name} → {target}" if original else f"→ {target}"
        parts.append(f"{display_name(row.address_mode)} · {change}")
    if row.port_mode != NatPortMode.PRESERVE:
        parts.append(_port_change(row))
    value = ", ".join(parts) or "Unchanged"
    if row.trigger == NatTranslationTrigger.POOL_EXHAUSTED:
        return f"Fallback · {value}"
    return value


def _interface_label(name: str, version: int | None) -> str:
    return f"{name} (IPv{version})" if version else name


def _address_target(row: CanonicalNatTranslationDTO) -> str:
    if isinstance(row, CanonicalNatTranslationHydratedDTO):
        if row.target_object is not None:
            prefix = "Pool " if row.address_source == NatAddressSource.POOL else ""
            return f"{prefix}{row.target_object.name}"
        if row.target_interface is not None:
            return _interface_label(row.target_interface.name, row.interface_ip_version)
    return display_name(row.address_source)


def _port_change(row: CanonicalNatTranslationDTO) -> str:
    if row.fixed_port is not None:
        return f"Port → {row.fixed_port}"
    if row.port_offset is not None:
        return f"Port offset {row.port_offset:+}"
    if row.allocate_port_from is not None:
        return f"Dynamic (PAT) · {_port_range(row.allocate_port_from, row.allocate_port_to)}"
    return "Dynamic (PAT)"


def _port_range(start: int, end: int | None) -> str:
    return str(start) if end is None or start == end else f"{start}–{end}"


def render_rule_heading(detail: CanonicalNatRuleDetailDTO) -> None:
    rule = detail.rule
    st.subheader(rule.name, anchor=False)
    action = (
        "Unresolved action"
        if rule.normalization_status == NatNormalizationStatus.UNRESOLVED
        else display_name(rule.action)
    )
    st.caption(f"{direction(rule)} · {rule_status(rule)} · {action}")
    if rule.description:
        st.text(rule.description)


def render_rule_parameters(detail: CanonicalNatRuleDetailDTO) -> None:
    rule = detail.rule
    with st.expander("Rule parameters"):
        mode = display_name(rule.egress_mode)
        if detail.egress_override_interface:
            mode = f"Override · {detail.egress_override_interface.name}"
        parameters = {
            "Outgoing interface": mode,
            "Proxy ARP": display_name(rule.proxy_arp_mode)
            if rule.proxy_arp_mode
            else "Default",
            "DNS rewrite": "Enabled" if rule.dns_rewrite else "Disabled",
            "Match side": display_name(rule.match_side)
            if rule.match_side
            else "Either",
        }
        st.dataframe(
            [{"Parameter": key, "Value": value} for key, value in parameters.items()],
            hide_index=True,
            width="stretch",
        )


_ORIGINAL_FIELDS = {
    "Source zone": (NatOperandRole.INGRESS_ZONE, NatOperandRole.INGRESS_INTERFACE),
    "Destination zone": (
        NatOperandRole.ROUTED_EGRESS_ZONE,
        NatOperandRole.ROUTED_EGRESS_INTERFACE,
    ),
    "Source address": (NatOperandRole.SRC_OBJECT, NatOperandRole.SRC_INTERFACE_ADDRESS),
    "Destination address": (
        NatOperandRole.DST_OBJECT,
        NatOperandRole.DST_INTERFACE_ADDRESS,
    ),
    "Service": (
        NatOperandRole.SERVICE,
        NatOperandRole.PROTOCOL,
        NatOperandRole.SRC_PORT,
        NatOperandRole.DST_PORT,
    ),
}


def _match_value(
    row: CanonicalNatRuleOperandHydratedDTO, hints: dict[UUID, str]
) -> str:
    value = operand_value(row)
    if row.role in (
        NatOperandRole.INGRESS_INTERFACE,
        NatOperandRole.ROUTED_EGRESS_INTERFACE,
    ):
        hint = hints.get(row.target_interface_id) if row.target_interface_id else None
        value = f"{hint} (interface {value})" if hint else f"Interface {value}"
    elif row.role in (
        NatOperandRole.SRC_INTERFACE_ADDRESS,
        NatOperandRole.DST_INTERFACE_ADDRESS,
    ):
        value = f"IP of {value}"
    elif row.role == NatOperandRole.SRC_PORT:
        value = f"src {value}"
    elif row.role == NatOperandRole.DST_PORT:
        value = f"dst {value}"
    return f"not {value}" if row.operator == NatOperandOperator.NOT_IN else value


def _nat_columns(detail: CanonicalNatRuleDetailDTO) -> dict[str, str]:
    if detail.rule.normalization_status == NatNormalizationStatus.UNRESOLVED:
        return {"NAT type": "Unresolved", "SNAT mode": "—", "DNAT mode": "—"}

    modes: dict[str, list[str]] = {"source": [], "destination": []}
    for item in detail.translations:
        if item.address_mode != NatAddressMode.PRESERVE:
            mode = display_name(item.address_mode)
        elif item.port_mode == NatPortMode.ALLOCATE:
            mode = "Dynamic (PAT)"
        elif item.port_mode != NatPortMode.PRESERVE:
            mode = f"Port only ({item.port_mode})"
        else:
            continue
        if mode not in modes[item.side]:
            modes[item.side].append(mode)

    source = " / ".join(modes["source"])
    destination = " / ".join(modes["destination"])
    if source and destination:
        nat_type = "Twice NAT"
    elif source:
        nat_type = "SNAT"
    elif destination:
        nat_type = "DNAT"
    else:
        nat_type = "No NAT"
    return {
        "NAT type": nat_type,
        "SNAT mode": source or "—",
        "DNAT mode": destination or "—",
    }


def packet_fields(
    detail: CanonicalNatRuleDetailDTO, hints: dict[UUID, str]
) -> dict[str, str]:
    rule = detail.rule
    fields: dict[str, str] = {}
    clauses = {row.clause_no for row in detail.operands}
    for label, roles in _ORIGINAL_FIELDS.items():
        values = [
            _match_value(row, hints)
            for role in roles
            for row in detail.operands
            if row.role == role
        ]
        if label == "Destination zone" and detail.egress_override_interface:
            values.append(f"Forced exit via {detail.egress_override_interface.name}")
        if len(clauses) > 1:
            fields[label] = "See conditions"
        elif not detail.operands and rule.match_mode != NatMatchMode.ALL:
            fields[label] = "Unavailable"
        else:
            fields[label] = " · ".join(values) or "Any"
    fields.update(_translated_fields(detail))
    if rule.normalization_status == NatNormalizationStatus.UNRESOLVED:
        return dict.fromkeys(fields, "Unresolved")
    return fields


def _translated_fields(detail: CanonicalNatRuleDetailDTO) -> dict[str, str]:
    fields = {
        "Translated source address": "Unchanged",
        "Translated destination address": "Unchanged",
        "Translated source port": "Unchanged",
        "Translated destination port": "Unchanged",
    }
    for side in ("source", "destination"):
        addresses, ports = [], []
        for item in detail.translations:
            if item.side != side:
                continue
            prefix = (
                "Fallback · "
                if item.trigger == NatTranslationTrigger.POOL_EXHAUSTED
                else ""
            )
            if item.address_mode != NatAddressMode.PRESERVE:
                addresses.append(prefix + _address_target(item))
            if item.port_mode != NatPortMode.PRESERVE:
                ports.append(
                    prefix
                    + (
                        str(item.fixed_port)
                        if item.fixed_port is not None
                        else _port_change(item)
                    )
                )
        if addresses:
            fields[f"Translated {side} address"] = " · ".join(addresses)
        if ports:
            fields[f"Translated {side} port"] = " · ".join(ports)
    return fields


def render_conditions(detail: CanonicalNatRuleDetailDTO) -> None:
    rule = detail.rule
    st.markdown("**Traffic matching**")
    if detail.operands:
        clauses = _group_conditions(detail.operands)
        for index, clause in enumerate(clauses.values()):
            if index:
                st.markdown("**OR**")
            rows = []
            for (role, operator), values in clause.items():
                if operator == NatOperandOperator.NOT_IN:
                    value = "Except " + ", ".join(values)
                else:
                    value = " or ".join(values)
                rows.append({"Field": operand_label(role), "Value": value})
            st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.write(match_summary(rule, detail.operands))
    st.markdown("**Translations**")
    if detail.translations:
        st.dataframe(
            [
                {
                    "Side": display_name(row.side),
                    "Order": row.position,
                    "Change": translation_summary(row),
                    "Options": translation_options(row),
                }
                for row in detail.translations
            ],
            hide_index=True,
            width="stretch",
        )
    else:
        st.write("Addresses and ports are preserved.")
    render_rule_parameters(detail)


def translation_options(row: CanonicalNatTranslationDTO) -> str:
    options = [
        label
        for enabled, label in (
            (row.pat_round_robin, "Round robin"),
            (row.pat_extended, "Extended PAT"),
            (row.pat_flat, "Flat"),
            (row.pat_include_reserve, "Include reserve"),
        )
        if enabled
    ]
    if row.static_mapping:
        options.append(display_name(row.static_mapping))
    if row.pat_block_allocation:
        options.append(
            f"Blocks of {row.pat_block_size} · max {row.pat_max_blocks_per_host} per host"
        )
    if row.pat_block_assignment:
        options.append(str(row.pat_block_assignment))
    return " · ".join(options)


def render_rule_issues(
    rule: CanonicalNatRuleDTO, issues: list[CanonicalIssueDTO]
) -> None:
    for issue in issues:
        if issue.entity_key == rule.rule_key:
            line = (
                f"Line {issue.source_line_start} · " if issue.source_line_start else ""
            )
            st.warning(f"{line}{issue.message}")
