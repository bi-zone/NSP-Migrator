from dataclasses import replace
from uuid import UUID

import pandas as pd
import streamlit as st

from app.modules.canonical.application.use_cases.get_canonical_snapshot import (
    GetCanonicalSnapshotQuery,
)
from app.modules.canonical.nat.domain.enums import (
    NatOperandRole,
    NatTranslationSide,
)
from app.modules.mapping.application.nat.edit_ports import (
    SetNatRulePatPorts,
)
from app.modules.mapping.application.nat.models import (
    NatOperandMapping,
    NatRuleProjection,
)
from app.modules.mapping.application.nat.policy import (
    INTERFACE_ZONE_ROLE,
    INTERFACE_ZONE_TYPES,
    SNAT_PORT_MODES,
)
from app.modules.mapping.application.nat.zones import (
    AssignNatInterfaceZonesCommand,
    AssignNatRuleZonesCommand,
)
from app.modules.mapping.domain.enums import MappingEntityType
from app.modules.mapping.domain.nat_scope import (
    NatMappingScope,
    interface_zone_targets,
)
from streamlit_app.components.canonical.nat_rules import (
    direction,
    match_summary,
    translation_summary,
)
from streamlit_app.components.canonical.rule_selection import dataframe_selection_state
from streamlit_app.components.mapped_rules.actions_toolbar import render_auto_create_tab
from streamlit_app.components.mapped_rules.cache import (
    SdwanCatalogTableRow,
    invalidate_after_scope_mapping_mutation,
    load_cached_mapping_result_details,
    load_cached_nat_projection,
    load_cached_sdwan_catalog_rows,
)
from streamlit_app.components.mapped_rules.mapping_details import (
    MAPPING_DETAIL_SECTIONS,
    render_selected_mapping_result_editor,
)
from streamlit_app.components.mapped_rules.utils import (
    StatusStyleColor,
    status_cell_style,
)
from streamlit_app.components.nat_table import render_partial_nat_warning
from streamlit_app.components.trace.view_model import build_trace_url
from streamlit_app.services.use_cases import (
    get_assign_nat_interface_zones,
    get_canonical_snapshot,
    get_edit_nat_rule_mapping,
    run_async,
)

INTERFACE_ROLES = {
    NatOperandRole.INGRESS_INTERFACE: "Source",
    NatOperandRole.ROUTED_EGRESS_INTERFACE: "Destination",
}


def render_nat_scope(scope: NatMappingScope) -> None:
    try:
        projection = load_cached_nat_projection(scope.id)
        zones = load_cached_sdwan_catalog_rows(scope.id, MappingEntityType.ZONE)
    except Exception as error:
        st.error(f"Failed to load NAT mapping: {error}")
        return

    scope = projection.scope
    needs_mapping = sum(bool(rule.needs_mapping) for rule in projection.rules)
    limited = sum(bool(rule.limitations) for rule in projection.rules)
    st.caption(
        f"Install On · {scope.sdwan_target_name} | {scope.rules_priority.value.upper()}"
    )
    if message := st.session_state.pop(_zone_notice_key(scope.id), None):
        st.success(message)
    render_partial_nat_warning(projection.rules)
    if needs_mapping:
        st.warning(f"Правил, требующих сопоставления: {needs_mapping}")
    if limited:
        st.error(f"Правил с ошибками сопоставления: {limited}")
    if not needs_mapping and not limited:
        st.success("CSP preview ready for all rules.")

    with st.expander("Bulk actions"):
        zone_tab, create_tab = st.tabs(
            ["Assign zone for all rules", "Auto-create unresolved"]
        )
        with zone_tab:
            directions = {
                target.role
                for detail in scope.source_rules
                for target in interface_zone_targets(detail)
                if not target.is_any
            }
            if directions:
                _render_bulk_zone_form(scope, zones, directions)
            else:
                st.info("No interfaces in this scope require zone confirmation.")
        with create_tab:
            render_auto_create_tab(scope.id, is_nat=True)

    selected = _render_tables(scope.id, projection.rules, zones)
    if selected is not None:
        _render_rule_details(scope, selected, zones)


_TABLE_FIELDS = {
    "Source zone": "src_zone",
    "Destination zone": "dst_zone",
    "Source address": "src_address",
    "Destination address": "dst_address",
    "Service": "service",
    "SNAT": "snat",
    "DNAT": "dnat",
    "Type": "nat_type",
}


def _render_tables(
    scope_id: UUID, rules: list[NatRuleProjection], zones: list[SdwanCatalogTableRow]
) -> NatRuleProjection | None:
    zone_names = {int(zone.id): zone.name for zone in zones}
    # Keep plan positions while indexing selection and styles by displayed row.
    policies = [
        (position, item)
        for position, item in enumerate(rules, 1)
        if item.combined_into_rule_id is None
    ]
    mapped = pd.DataFrame(
        _mapped_row(position, item, zone_names) for position, item in policies
    )
    table_key = f"nat_policy_rows_{scope_id}"
    selection_key = f"nat_selected_policy_{scope_id}"
    rule_ids = [item.source.rule.id for _, item in policies]
    selected_id = st.session_state.get(selection_key)
    selected_rows = [rule_ids.index(selected_id)] if selected_id in rule_ids else []

    def remember_selection() -> None:
        rows = st.session_state[table_key]["selection"]["rows"]
        st.session_state[selection_key] = (
            rule_ids[rows[0]] if rows and 0 <= rows[0] < len(rule_ids) else None
        )

    st.subheader("Mapped policies")
    st.caption(
        "Select a rule to assign zones and objects. Yellow fields need mapping. "
        "Red fields have mapping errors. Green fields are mapped."
    )
    event = st.dataframe(
        mapped.style.apply(
            lambda row: _mapped_row_styles(row, policies[int(row.name)][1]), axis=1
        ),
        key=table_key,
        width="stretch",
        height=420,
        hide_index=True,
        column_config={
            "Order": st.column_config.NumberColumn("#", width="small"),
            "Rule": st.column_config.TextColumn("Rule", width="medium", pinned=True),
            "Status": st.column_config.TextColumn(
                "Status", width="medium", pinned=True
            ),
            "Issues": st.column_config.TextColumn("Issues", width="large"),
        },
        selection_mode="single-row",
        selection_default=dataframe_selection_state(selected_rows),
        on_select=remember_selection,
    )
    with st.expander("Canonical policies"):
        st.dataframe(
            [
                {
                    "Order": position,
                    "Rule": item.source.rule.name,
                    "Direction": (
                        "Bidirectional"
                        if item.target.get("nat_type") == "bidir"
                        else direction(item.source.rule)
                    ),
                    "Active": item.source.rule.enabled,
                    "Conditions": match_summary(item.source.rule, item.source.operands),
                    "SNAT": _source_rewrite(item, NatTranslationSide.SOURCE),
                    "DNAT": _source_rewrite(item, NatTranslationSide.DESTINATION),
                }
                for position, item in policies
            ],
            width="stretch",
            hide_index=True,
        )

    if not event.selection.rows:
        return None
    index = event.selection.rows[0]
    return policies[index][1] if 0 <= index < len(policies) else None


def _mapped_row(
    position: int, item: NatRuleProjection, zone_names: dict[int, str]
) -> dict[str, str | int | bool]:
    target = item.target
    statuses = []
    if item.needs_mapping:
        statuses.append("Требуется сопоставление")
    if item.limitations:
        statuses.append("Ошибка сопоставления")
    return {
        "Order": position,
        "Rule": target["name"],
        "Status": " · ".join(statuses) or "Preview ready",
        "Source zone": _target_zone(item, "src_zone", zone_names),
        "Destination zone": _target_zone(item, "dst_zone", zone_names),
        "Source address": _mapped_objects(item, "Source address"),
        "Destination address": _mapped_objects(item, "Destination address"),
        "Service": _mapped_objects(item, "Service"),
        "SNAT": _target_rewrite(item, "snat"),
        "DNAT": _target_rewrite(item, "dnat"),
        "Type": (
            "Bidirectional"
            if target.get("nat_type") == "bidir"
            else target.get("nat_type", "—")
        ),
        "Active": target["activated"],
        "Issues": item.pair_warning or " · ".join(
            dict.fromkeys(item.limitations + item.needs_mapping + ([item.snat_note] if item.snat_note else []))
        ),
    }


def _mapped_row_styles(row: pd.Series, item: NatRuleProjection) -> list[str]:
    colors = {"mapping": StatusStyleColor.YELLOW, "limited": StatusStyleColor.RED}
    issues = item.field_issues
    status = (
        StatusStyleColor.RED
        if item.limitations
        else StatusStyleColor.YELLOW
        if item.needs_mapping
        else StatusStyleColor.GREEN
    )
    styles = []
    for column, value in row.items():
        if column == "Status":
            styles.append(status_cell_style(status))
        elif field := _TABLE_FIELDS.get(column):
            issue = issues.get(field)
            color = (
                colors[issue]
                if issue
                else (
                    StatusStyleColor.GRAY
                    if value in ("—", "No zone condition", "Not applicable")
                    else StatusStyleColor.GREEN
                )
            )
            styles.append(status_cell_style(color))
        else:
            styles.append("")
    return styles


def _source_rewrite(item: NatRuleProjection, side: NatTranslationSide) -> str:
    return (
        " · ".join(
            translation_summary(row)
            for row in item.source.translations
            if row.side == side
        )
        or "Unchanged"
    )


def _target_zone(
    item: NatRuleProjection, field: str, zone_names: dict[int, str]
) -> str:
    if item.combined_into_rule_id is not None:
        return "—"
    if field == "dst_zone" and item.target.get("nat_type") == "dnat":
        return "Not applicable"
    selected_ids = item.target["endpoint"][field]["zones"]
    if selected_ids:
        names = [
            f"{zone_names.get(zone_id, 'Zone')} (#{zone_id})"
            for zone_id in selected_ids
        ]
        return ", ".join(names)
    if item.field_issues.get(field) == "mapping":
        return "Select a zone"
    if field in item.field_issues:
        return "Zone required"
    return "No zone condition"


def _mapped_objects(
    item: NatRuleProjection, role: str, *, address_id: int | None = None
) -> str:
    return (
        ", ".join(
            dict.fromkeys(
                f"{row.target_details.name} (#{row.target_details.sdwan_id})"
                for row in item.mappings
                if row.role == role
                and row.target_details is not None
                and (address_id is None or row.target_details.sdwan_id == address_id)
            )
        )
        or "—"
    )


def _snat_host_range_summary(item: NatRuleProjection) -> str:
    host_range = item.snat_host_range
    if host_range is None:
        return ""
    host = host_range.host
    status = "создастся при отправке" if host_range.needs_creation else "уже есть в CSP"
    return f"Host → ip_range · {host}–{host} ({status})"


def _target_rewrite(
    item: NatRuleProjection, side: str, *, show_interface_address: bool = False
) -> str:
    rewrite = item.target.get(side)
    if rewrite is None:
        return "—"
    mode = rewrite["mode"]
    if mode == "unsupported":
        return "Unavailable in Mapping"
    interfaces = {"in_iface": "Input interface", "out_iface": "Output interface"}
    parts = [interfaces.get(mode, mode.replace("_", " "))]
    if show_interface_address and mode in interfaces:
        interface = interfaces[mode].lower()
        parts.append(f"Source becomes the IP of the packet’s {interface}")
    host_range = _snat_host_range_summary(item) if side == "snat" else ""
    if host_range:
        parts.append(host_range)
    elif address := rewrite.get("translated_address"):
        name = _mapped_objects(
            item, f"{side.upper()} translated address", address_id=address["id"]
        )
        parts.append(name if name != "—" else f"{address['type']} (#{address['id']})")
    if ports := rewrite.get("translated_port"):
        first, last = ports["from"], ports["to"]
        parts.append(f"Port {first}" if first == last else f"Ports {first}–{last}")
    elif show_interface_address and mode in SNAT_PORT_MODES:
        parts.append("SNAT translated port left blank")
    return " · ".join(parts)


def _render_rule_details(
    scope: NatMappingScope, item: NatRuleProjection, zones: list[SdwanCatalogTableRow]
) -> None:
    st.subheader(f"Mapping details · {item.target['name']}")
    _render_trace_link(scope, item)
    _render_match_comparison(item, zones)
    _render_translation_comparison(item)
    if item.ready:
        st.success("CSP preview ready")
    if item.needs_mapping:
        reasons = "\n".join(f"- {reason}" for reason in dict.fromkeys(item.needs_mapping))
        st.markdown(f"**Требуется сопоставление**\n\n{reasons}")
    if item.limitations:
        st.error("\n".join(f"- {reason}" for reason in dict.fromkeys(item.limitations)))
    _render_rule_zone_form(scope, item, zones)
    if item.can_edit_snat_ports:
        _render_pat_ports_form(scope, item)
    _render_object_details(scope.id, item)
    with st.expander("CSP preview"):
        st.json(item.target)


def _render_trace_link(scope: NatMappingScope, item: NatRuleProjection) -> None:
    try:
        result = run_async(get_canonical_snapshot().execute(
            GetCanonicalSnapshotQuery(scope.canonical_snapshot_id, include_graph=False)
        ))
    except Exception as error:
        st.caption(f"Trace unavailable · {error}")
        return
    st.link_button(
        "Open ASA line in Trace",
        build_trace_url(
            source_snapshot_id=str(result.snapshot.source_snapshot_id),
            canonical_snapshot_id=str(scope.canonical_snapshot_id),
            canonical_kind="nat_rule",
            canonical_id=str(item.source.rule.id),
        ),
    )


def _render_pat_ports_form(scope: NatMappingScope, item: NatRuleProjection) -> None:
    rule_id = item.source.rule.id
    saved = ""
    if item.snat_ports is not None:
        first, last = item.snat_ports
        saved = str(first) if first == last else f"{first}-{last}"
    with st.form(f"nat_snat_ports_{scope.id}_{rule_id}_{saved}"):
        value = st.text_input(
            "Translated source port",
            value=saved,
            placeholder="5800 or 5800-6000",
            help="Use 5700–65535. Leave blank to keep the packet’s source port.",
        )
        apply = st.form_submit_button("Apply")
    if apply:
        try:
            run_async(get_edit_nat_rule_mapping().execute(
                SetNatRulePatPorts(scope.id, rule_id, value)
            ))
        except Exception as error:
            st.error(str(error))
            return
        invalidate_after_scope_mapping_mutation(scope.id)
        st.rerun()


def _render_rule_zone_form(
    scope: NatMappingScope, item: NatRuleProjection, zones: list[SdwanCatalogTableRow]
) -> None:
    targets = interface_zone_targets(item.source)
    if not targets:
        return
    if not zones:
        st.info("No SD-WAN zones found.")
        return
    rule_id = item.source.rule.id
    directions = list(dict.fromkeys(target.role for target in targets))
    direction = st.selectbox(
        "Direction",
        directions,
        format_func=INTERFACE_ROLES.__getitem__,
        key=f"nat_rule_zone_direction_{scope.id}_{rule_id}",
    )
    mode = item.target.get("snat", {}).get("mode")
    requires_interface_zone = direction == INTERFACE_ZONE_ROLE.get(mode)
    zone_names = {
        int(zone.id): zone.name
        for zone in zones
        if not requires_interface_zone or zone.zone_type in INTERFACE_ZONE_TYPES
    }
    side_targets = [target for target in targets if target.role == direction]
    if side_targets[0].is_any and st.button(
        "Назначить все доступные зоны",
        key=f"nat_all_zones_{scope.id}_{rule_id}_{direction}",
        disabled=not zone_names,
    ):
        _save_zone_assignment(
            AssignNatRuleZonesCommand(
                scope.id, rule_id, {side_targets[0].id: tuple(zone_names)}
            ),
            f"{INTERFACE_ROLES[direction]} · назначено зон — {len(zone_names)}.",
        )
    assignments = {}
    with st.form(f"nat_rule_zones_{scope.id}_{rule_id}_{direction}"):
        st.markdown("**SD-WAN zones**")
        if requires_interface_zone:
            st.caption(
                f"Зона {'источника' if direction == NatOperandRole.INGRESS_INTERFACE else 'назначения'} "
                "должна быть LAN или WAN (LLD FR.NAT.02.27)."
            )
        for target in side_targets:
            label = f"{INTERFACE_ROLES[target.role]} zone"
            if target.id == rule_id:
                label = "Destination zone (SNAT)"
            current = scope.interface_zones.get(target.id, ())
            selected = st.multiselect(
                f"{label} · {target.interface_name}",
                list(zone_names),
                format_func=zone_names.__getitem__,
                default=[zone_id for zone_id in current if zone_id in zone_names],
                key=f"nat_zone_{scope.id}_{target.id}_{current}",
            )
            assignments[target.id] = tuple(selected)
            if target.interface_id and (
                hint := scope.interface_zone_hints.get(target.interface_id)
            ):
                st.caption(f"Canonical zone · {hint}")
        label = INTERFACE_ROLES[direction]
        apply = st.form_submit_button(f"Save {label} zones", type="primary")
    if apply:
        _save_zone_assignment(
            AssignNatRuleZonesCommand(scope.id, rule_id, assignments),
            f"{label} zones saved for this rule.",
        )


def _render_match_comparison(
    item: NatRuleProjection, zones: list[SdwanCatalogTableRow]
) -> None:
    source, target = st.columns(2)
    with source:
        st.markdown("**Canonical match criteria**")
        st.text(match_summary(item.source.rule, item.source.operands))
    with target:
        st.markdown("**CSP match criteria**")
        zone_names = {int(zone.id): zone.name for zone in zones}
        for role, field in (
            ("Source zone", "src_zone"),
            ("Destination zone", "dst_zone"),
        ):
            st.text(f"{role} · {_target_zone(item, field, zone_names)}")
        for role in ("Source address", "Destination address", "Service"):
            st.text(f"{role} · {_mapped_objects(item, role)}")


def _render_translation_comparison(item: NatRuleProjection) -> None:
    source, target = st.columns(2)
    with source:
        st.markdown("**Canonical translation**")
        for side, label in (
            (NatTranslationSide.SOURCE, "SNAT"),
            (NatTranslationSide.DESTINATION, "DNAT"),
        ):
            st.text(f"{label} · {_source_rewrite(item, side)}")
    with target:
        st.markdown("**CSP translation**")
        for rewrite in ("snat", "dnat"):
            st.text(
                f"{rewrite.upper()} · "
                f"{_target_rewrite(item, rewrite, show_interface_address=True)}"
            )
        if item.after_dnat is not None:
            addresses = item.after_dnat["destination_address"]
            by_id = {
                row.target_details.sdwan_id: row.target_details.str_value
                for row in item.mappings
                if row.entity_type == MappingEntityType.ADDR and row.target_details
            }
            values = ", ".join(by_id.get(ref["id"], str(ref["id"])) for ref in addresses)
            st.text(f"SNAT matches destination after DNAT · {values or '—'}")
            if port := item.after_dnat["destination_port"]:
                st.text(f"SNAT matches destination port after DNAT · {port}")


def _render_object_details(scope_id: UUID, item: NatRuleProjection) -> None:
    if not item.mappings:
        return
    host_range = _snat_host_range_summary(item)
    rows = st.dataframe(
        [
            {
                "Role": row.role,
                "Canonical": f"{row.canonical_group_name} → {row.canonical_name}"
                if row.canonical_group_name
                else row.canonical_name,
                "Mapped": row.target_details.name if row.target_details else "—",
                "Type / protocol": row.target_details.type
                if row.target_details
                else "—",
                "Value": row.target_details.str_value if row.target_details else "—",
                "ASA value": row.canonical_value or "—",
                "Status": (
                    host_range
                    if row.field == "snat" and host_range
                    else _operand_mapping_status(row)
                ),
            }
            for row in item.mappings
        ],
        key=f"nat_objects_{scope_id}_{item.source.rule.id}",
        width="stretch",
        hide_index=True,
        selection_mode="single-row",
        on_select="rerun",
    ).selection.rows
    if not rows or rows[0] >= len(item.mappings):
        return
    mapping = item.mappings[rows[0]]
    if mapping.result is None:
        return
    section = next(
        section
        for section in MAPPING_DETAIL_SECTIONS
        if section.entity_type == mapping.entity_type
    )
    try:
        details = load_cached_mapping_result_details(scope_id, mapping.result.id)
        with st.expander("Edit shared object mapping", expanded=True):
            render_selected_mapping_result_editor(
                details=details,
                section=replace(section, title=mapping.role),
                canonical_evidence=None,
                mapping_scope_id=scope_id,
            )
    except Exception as error:
        st.error(f"Failed to load selected mapping result: {error}")


def _operand_mapping_status(row: NatOperandMapping) -> str:
    if row.target_details is not None:
        return "Mapped"
    return row.result.result_status.value if row.result is not None else "Mapping needed"


def _zone_notice_key(scope_id: UUID) -> str:
    return f"nat_zone_assignment_notice_{scope_id}"


def _render_bulk_zone_form(
    scope: NatMappingScope,
    zones: list[SdwanCatalogTableRow],
    directions: set[NatOperandRole],
) -> None:
    if not zones:
        st.info("No SD-WAN zones found.")
        return
    zone_names = {int(zone.id): zone.name for zone in zones}
    st.caption("Массовое назначение пропускает стороны с интерфейсом Any.")
    with st.form(f"nat_confirm_zones_{scope.id}_bulk"):
        direction = st.selectbox(
            "Direction",
            [role for role in INTERFACE_ROLES if role in directions],
            format_func=INTERFACE_ROLES.__getitem__,
        )
        selected = st.multiselect(
            "SD-WAN zones",
            list(zone_names),
            format_func=zone_names.__getitem__,
        )
        apply = st.form_submit_button("Assign zones", type="primary")
    if not apply:
        return
    if not selected:
        st.warning("Выберите хотя бы одну зону для массового назначения.")
        return
    names = ", ".join(zone_names[zone_id] for zone_id in selected)
    label = INTERFACE_ROLES[direction]
    _save_zone_assignment(
        AssignNatInterfaceZonesCommand(scope.id, direction, tuple(selected)),
        f"{label} zones confirmed for applicable rules in this scope · {names}",
    )


def _save_zone_assignment(
    command: AssignNatInterfaceZonesCommand | AssignNatRuleZonesCommand, message: str
) -> None:
    try:
        run_async(get_assign_nat_interface_zones().execute(command))
    except Exception as error:
        st.error(f"Zone assignment failed: {error}")
        return
    invalidate_after_scope_mapping_mutation(command.scope_id)
    st.session_state[_zone_notice_key(command.scope_id)] = message
    st.rerun()
