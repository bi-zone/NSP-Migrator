from typing import Any
from uuid import UUID

import pandas as pd
import streamlit as st

from app.modules.canonical.nat.domain.enums import NatProxyArpMode
from app.modules.execute.application.use_cases.push_nat_rules import (
    NatCatalogNames,
    NatExecutePlan,
    NatPlanRule,
    NatPushBatch,
    NatPushResult,
    PushNatRulesUseCase,
)
from app.modules.execute.domain.enums import RuleMatchStatus
from streamlit_app.components.mapped_rules.cache import (
    invalidate_after_sdwan_catalog_mutation,
)
from streamlit_app.components.mapped_rules.utils import (
    StatusStyleColor,
    status_cell_style,
)
from streamlit_app.components.nat_table import render_partial_nat_warning
from streamlit_app.services.use_cases import (
    get_nat_mapping_scope,
    get_push_nat_rules,
    run_async,
)

_SECTIONS = {
    RuleMatchStatus.NEW: ("Valid rules", "Valid for apply"),
    RuleMatchStatus.EXACT_MATCH: (
        "Matched exactly rules",
        "Found matched rules on SD-WAN",
    ),
    RuleMatchStatus.COVERED_MATCH: ("Covered rules", "Found covered rules on SD-WAN"),
    RuleMatchStatus.MATCH_ERROR: ("Error rules", "Errors through analyze"),
}


def render_nat_execute(scope_id: UUID) -> None:
    scope = run_async(get_nat_mapping_scope().execute(scope_id))
    if scope is None:
        st.info(
            "This NAT mapping scope has expired. Prepare it again in Canonical rules."
        )
        return

    st.subheader(f"NAT · {scope.title}")
    st.caption(f"{scope.sdwan_target_name} · VPC {scope.vpc_id}")
    use_case = get_push_nat_rules()
    plan_key = f"nat_execute_plan_{scope_id}"
    plan_id = st.session_state.get(plan_key)
    plan = use_case.get_plan(plan_id) if plan_id is not None else None

    label = "Prepare a new execute plan" if plan is not None else "Prepare execute plan"
    st.button(
        label,
        type="primary" if plan is None else "secondary",
        on_click=_prepare,
        args=(use_case, scope_id, plan_key),
    )
    if prepare_error := st.session_state.pop(f"{plan_key}_error", None):
        st.error(prepare_error)
        return

    if plan is None:
        if plan_id is not None:
            st.info("NAT execute plan expired. Prepare a new plan.")
        return

    if plan.invalidated:
        st.warning("Mapping or CSP policies changed. Prepare a new NAT execute plan.")
        return

    conflicts, eligible_count = _render_plan(plan)
    if plan.result is not None:
        _render_result(use_case, plan.id, plan.result)
        return

    _render_push(use_case, plan, conflicts, eligible_count)


def _prepare(use_case: PushNatRulesUseCase, scope_id: UUID, plan_key: str) -> None:
    try:
        with st.spinner("Preparing..."):
            st.session_state[plan_key] = run_async(use_case.prepare(scope_id)).id
    except Exception as error:
        st.session_state[f"{plan_key}_error"] = (
            f"Error preparing NAT execute plan · {error}"
        )


def _render_push(
    use_case: PushNatRulesUseCase,
    plan: NatExecutePlan,
    conflicts: list[NatPlanRule],
    eligible_count: int,
) -> None:
    choices: dict[UUID, bool] = {}
    if conflicts:
        st.warning(
            "Push adds the rule at the end of its priority. Earlier CSP policies "
            "may still translate overlapping traffic first."
        )
    for rule in conflicts:
        policy = rule.match.policy
        assert policy is not None
        decision = st.radio(
            f"{rule.projection.target['name']} · CSP policy #{policy.policy_id}",
            ("Skip", "Push"),
            index=None,
            horizontal=True,
            key=f"nat_conflict_{plan.id}_{rule.id}",
        )
        if decision is not None:
            choices[rule.id] = decision == "Push"
    count = eligible_count + sum(choices.values())
    if push_error := st.session_state.pop(f"nat_push_error_{plan.id}", None):
        st.error(push_error)
    report_only = count == 0 and any(rule.mapping_skipped for rule in plan.rules)
    st.button(
        "Сохранить отчёт без отправки в CSP"
        if report_only
        else f"Push {count} rules to SD-WAN",
        type="primary",
        disabled=len(choices) != len(conflicts) or (not report_only and count == 0),
        on_click=_push,
        args=(use_case, plan, choices),
    )


def _push(
    use_case: PushNatRulesUseCase, plan: NatExecutePlan, choices: dict[UUID, bool]
) -> None:
    try:
        with st.spinner("Applying..."):
            run_async(use_case.execute(plan.id, choices))
    except Exception as error:
        if not plan.invalidated:
            st.session_state[f"nat_push_error_{plan.id}"] = (
                f"Error applying NAT rules · {error}"
            )
    finally:
        if plan.result is not None and any(
            rule.projection.pending_snat_host is not None for rule in plan.rules
        ):
            invalidate_after_sdwan_catalog_mutation(plan.scope_id)


def _render_plan(plan: NatExecutePlan) -> tuple[list[NatPlanRule], int]:
    groups: dict[RuleMatchStatus, list[NatPlanRule]] = {
        status: [] for status in _SECTIONS
    }
    conflicts = []
    combined = []
    skipped = []
    for rule in plan.rules:
        if rule.projection.combined_into_rule_id is not None:
            combined.append(rule)
        elif rule.mapping_skipped:
            skipped.append(rule)
        elif rule.match.conflict:
            conflicts.append(rule)
        else:
            groups[rule.match.status].append(rule)

    render_partial_nat_warning(rule.projection for rule in plan.rules)
    _render_summary(
        {status: len(rules) for status, rules in groups.items()},
        len(conflicts),
        len(skipped),
    )
    for status, rules in groups.items():
        if rules:
            with st.expander(f"{_SECTIONS[status][0]} [{len(rules)}]"):
                _render_rules(
                    rules,
                    plan.names,
                    paired=status
                    in {
                        RuleMatchStatus.EXACT_MATCH,
                        RuleMatchStatus.COVERED_MATCH,
                    },
                )
    if skipped:
        with st.expander(
            f"SKIPPED · Ошибки сопоставления [{len(skipped)}]", expanded=True
        ):
            _render_rules(skipped, plan.names, paired=False)
    if conflicts:
        st.markdown(f"#### Conflicting rules [{len(conflicts)}]")
        _render_rules(conflicts, plan.names, paired=True)
    if combined:
        names = {str(rule.id): rule.projection.target["name"] for rule in plan.rules}
        with st.expander(f"Combined Bidirectional rules [{len(combined)}]"):
            st.dataframe(
                [
                    {
                        "Policy": rule.projection.target["name"],
                        "Combined into": names.get(
                            str(rule.projection.combined_into_rule_id)
                        ),
                    }
                    for rule in combined
                ],
                hide_index=True,
            )
    return conflicts, len(groups[RuleMatchStatus.NEW])


def _render_summary(
    counts: dict[RuleMatchStatus, int], conflicts: int, skipped: int
) -> None:
    rows = [
        ("Analyzed rules", sum(counts.values()) + conflicts + skipped, None),
        (
            _SECTIONS[RuleMatchStatus.NEW][1],
            counts[RuleMatchStatus.NEW],
            StatusStyleColor.GREEN,
        ),
        (
            _SECTIONS[RuleMatchStatus.EXACT_MATCH][1],
            counts[RuleMatchStatus.EXACT_MATCH],
            StatusStyleColor.YELLOW,
        ),
        (
            _SECTIONS[RuleMatchStatus.COVERED_MATCH][1],
            counts[RuleMatchStatus.COVERED_MATCH],
            StatusStyleColor.YELLOW,
        ),
        (
            _SECTIONS[RuleMatchStatus.MATCH_ERROR][1],
            counts[RuleMatchStatus.MATCH_ERROR],
            StatusStyleColor.RED,
        ),
        ("SKIPPED · Ошибки сопоставления", skipped, StatusStyleColor.YELLOW),
        ("Conflicts", conflicts, StatusStyleColor.YELLOW),
    ]
    metrics = pd.DataFrame(
        [(label, count) for label, count, _ in rows], columns=["Metric", "Value"]
    )
    colors = {
        label: status_cell_style(color)
        for label, count, color in rows
        if count and color is not None
    }
    st.markdown("#### Planned for apply and existing rules matching result")
    st.dataframe(
        metrics.style.apply(lambda row: ["", colors.get(row["Metric"], "")], axis=1),
        hide_index=True,
        width="content",
        column_config={
            "Metric": st.column_config.TextColumn(width="large"),
            "Value": st.column_config.NumberColumn(width="medium"),
        },
    )


def _render_rules(
    rules: list[NatPlanRule], names: NatCatalogNames, *, paired: bool
) -> None:
    rows = [_planned_row(rule, names) for rule in rules]
    if not paired:
        st.dataframe(rows, hide_index=True, width="stretch")
        return

    left, right = st.columns(2)
    with left:
        st.caption("Planned policies")
        st.dataframe(rows, hide_index=True, width="stretch")
    with right:
        st.caption("Existing SD-WAN policies")
        st.dataframe(
            [_existing_row(rule, names) for rule in rules],
            hide_index=True,
            width="stretch",
        )
    for rule in rules:
        if not rule.match.coverage and not rule.match.wider_zones:
            continue
        st.caption(f"Coverage · {rule.projection.target['name']}")
        for field in rule.match.wider_zones:
            st.write(f"{field} · CSP includes more zones")
        if rule.match.coverage:
            st.dataframe(
                [
                    {
                        "Field": detail.field.value,
                        "Covered by": detail.covering_value.value,
                        "Planned values": ", ".join(
                            value.value for value in detail.covered_values
                        ),
                    }
                    for detail in rule.match.coverage
                ],
                hide_index=True,
                width="stretch",
            )


def _planned_row(rule: NatPlanRule, names: NatCatalogNames) -> dict[str, Any]:
    payload = rule.projection.target
    row = {
        "Position": rule.position,
        "Policy": rule.projection.target["name"],
        **_rule_columns(payload, names),
        "Issues": f"#{rule.match.policy.policy_id} · {rule.match.reason}"
        if rule.match.policy and rule.match.reason
        else rule.match.reason,
    }
    if note := rule.projection.pair_warning or rule.projection.snat_note:
        row["Issues"] = " · ".join(filter(None, (note, row["Issues"])))
    if rule.mapping_skipped:
        row["Status"] = "SKIPPED"
    arp = rule.projection.source.rule.proxy_arp_mode
    if arp is not None:
        state = "включён" if arp == NatProxyArpMode.ENABLED else "отключён"
        row["Comment"] = f"Проверьте Proxy ARP на SD-WAN. На ASA он {state}."
    return row


def _existing_row(rule: NatPlanRule, names: NatCatalogNames) -> dict[str, Any]:
    policy = rule.match.policy
    assert policy is not None
    return {
        "Policy": f"{policy.name} (#{policy.policy_id})",
        "Priority / order": f"{policy.priority} · {policy.order}",
        **_rule_columns(policy.model_dump(), names),
    }


def _rule_columns(payload: dict[str, Any], names: NatCatalogNames) -> dict[str, Any]:
    endpoint = payload.get("endpoint", payload)
    return {
        "Type": payload.get("nat_type", ""),
        "Active": payload.get("activated"),
        "Source zones": _labels(
            (endpoint.get("src_zone") or {}).get("zones") or [], names.zones
        ),
        "Destination zones": _labels(
            (endpoint.get("dst_zone") or {}).get("zones") or [], names.zones
        ),
        "Source addresses": _labels(
            [row["id"] for row in payload.get("src_address", [])], names.addresses
        ),
        "Destination addresses": _labels(
            [row["id"] for row in payload.get("dst_address", [])], names.addresses
        ),
        "Services": _labels(payload.get("service", []), names.services),
        "SNAT": _rewrite(payload.get("snat"), names.addresses),
        "DNAT": _rewrite(payload.get("dnat"), names.addresses),
    }


def _labels(ids: list[int], names: dict[int, str]) -> str:
    return ", ".join(
        f"{names[item]} (#{item})" if item in names else f"#{item}" for item in ids
    )


def _rewrite(rewrite: dict[str, Any] | None, names: dict[int, str]) -> str:
    if not rewrite:
        return ""
    address = rewrite.get("translated_address")
    ports = rewrite.get("translated_port")
    items = [rewrite.get("mode", "")]
    if isinstance(address, dict) and "id" in address:
        items.append(_labels([address["id"]], names))
    if isinstance(ports, dict) and "from" in ports and "to" in ports:
        items.append(f"{ports['from']}–{ports['to']}")
    return " · ".join(items)


def _render_result(
    use_case: PushNatRulesUseCase, plan_id: UUID, batch: NatPushBatch
) -> None:
    st.markdown("#### Push rules to SD-WAN result")
    succeeded = sum(result.succeeded for result in batch.results)
    if succeeded:
        commit = f" (Commit #{batch.commit_id})" if batch.commit_id is not None else ""
        st.success(f"Created {succeeded} policies on SD-WAN{commit}")
    if succeeded != len(batch.results):
        if any(result.creation_unconfirmed for result in batch.results):
            st.error("CSP did not confirm which NAT policies were created.")
            st.info(
                "Review pending changes on CSP before preparing a new execute plan."
            )
        else:
            st.error(f"Failed to create {len(batch.results) - succeeded} policies")
            st.info("Prepare a new execute plan to retry failed policies.")
    if batch.skipped_rules:
        st.warning(f"Skipped policies · {', '.join(batch.skipped_rules)}")
    if batch.commit_error:
        st.error(f"Commit failed · {batch.commit_error}")
        if st.button("Retry Commit"):
            try:
                run_async(use_case.retry_commit(plan_id))
                st.rerun()
            except Exception as error:
                st.error(f"Commit retry failed · {error}")
    _render_report_status(use_case, plan_id, batch)
    for position, result in enumerate(batch.results, 1):
        _render_policy_result(position, result)


def _render_policy_result(position: int, result: NatPushResult) -> None:
    response = result.response
    status = f"HTTP {response.status_code}" if response else "No HTTP response"
    with st.expander(f"{result.rule_name} · {status}", expanded=not result.succeeded):
        if result.error:
            st.error(result.error)
        if result.sdwan_rule_id is not None:
            st.caption(f"CSP policy #{result.sdwan_rule_id}")
        if response and response.body:
            st.text_area(
                f"CSP response body {position}",
                value=response.body,
                height=180,
                disabled=True,
                label_visibility="collapsed",
            )
        elif response:
            st.caption("Empty response body.")
        elif not result.error:
            st.error(status)


def _render_report_status(
    use_case: PushNatRulesUseCase, plan_id: UUID, batch: NatPushBatch
) -> None:
    if batch.can_save_report and batch.report_id is None:
        st.warning("Не удалось сохранить отчёт о миграции. Повторите сохранение.")
        if st.button("Retry saving report"):
            try:
                result = run_async(use_case.retry_save_report(plan_id))
            except Exception as error:
                st.error(f"Report save failed · {error}")
            else:
                if result.report_id is None:
                    st.error("Report save failed. Try again.")
                else:
                    st.rerun()
    elif batch.report_id is not None:
        st.caption("Migration report saved in Reports.")
