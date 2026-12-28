from collections.abc import Callable
from typing import Any

from app.modules.execute.application.use_cases.push_nat_rules import (
    NatExecutePlan,
    NatPlanRule,
    NatPushBatch,
    NatPushResult,
)
from app.modules.execute.domain.enums import RuleMatchStatus
from app.modules.reports.application.services.report_rule_values_resolver import (
    ReportRuleValuesResolver,
)
from app.modules.reports.application.use_cases.save_nat_report import (
    SaveNatReportCommand,
    SaveNatReportUseCase,
)
from app.modules.reports.domain.enums import ReportRuleMigrationResult
from app.modules.reports.domain.value_objects import (
    NatReportDetails,
    NatRewriteSnapshot,
    ReportRuleSnapshot,
)


class ExecuteNatReportsWriter:
    def __init__(
        self, save_nat_report_use_case: Callable[[], SaveNatReportUseCase]
    ) -> None:
        self._save_nat_report_use_case = save_nat_report_use_case

    async def save_report(self, plan: NatExecutePlan, batch: NatPushBatch) -> None:
        assert batch.can_save_report
        resolver = ReportRuleValuesResolver(plan.catalog)
        results = {result.rule_id: result for result in batch.results}
        names = {rule.id: rule.projection.target["name"] for rule in plan.rules}
        rules = []
        for rule in plan.rules:
            pushed = results.get(rule.id)
            combined = rule.projection.combined_into_rule_id
            combined_name = names.get(combined) if combined is not None else None
            outcome, reason = _outcome(
                rule, pushed, rule.id in batch.skipped_conflict_ids, combined_name
            )
            if warning := rule.projection.pair_warning or rule.projection.snat_note:
                reason = f"{reason} · {warning}" if reason else warning
            target = rule.projection.target
            endpoint = target.get("endpoint", {})
            policy = rule.match.policy
            host = rule.projection.pending_snat_host
            range_values: tuple[str, ...] = ()
            if pushed is not None and pushed.snat_range is not None:
                address = pushed.snat_range
                range_values = (f"{address.ip_range_from}-{address.ip_range_to}",)
            elif host is not None:
                range_values = (f"{host}-{host}",)

            rules.append(
                ReportRuleSnapshot(
                    policy_name=names[rule.id],
                    action=None,
                    priority=rule.position,
                    src_zone_names=resolver.resolve_zone_names(
                        (endpoint.get("src_zone") or {}).get("zones") or ()
                    ),
                    dst_zone_names=resolver.resolve_zone_names(
                        (endpoint.get("dst_zone") or {}).get("zones") or ()
                    ),
                    src_addr_values=resolver.resolve_address_values(
                        item["id"] for item in target.get("src_address", ())
                    ),
                    dst_addr_values=resolver.resolve_address_values(
                        item["id"] for item in target.get("dst_address", ())
                    ),
                    service_values=resolver.resolve_service_values(
                        target.get("service", ())
                    ),
                    migration_result=outcome,
                    reason=reason,
                    nat_details=NatReportDetails(
                        source_rule_id=rule.id,
                        nat_type=target.get("nat_type"),
                        active=rule.projection.source.rule.enabled,
                        placement=plan.placement,
                        snat=_rewrite(target.get("snat"), resolver, range_values),
                        dnat=_rewrite(target.get("dnat"), resolver),
                        combined_into_rule_id=combined,
                        combined_into_name=combined_name,
                        related_policy_id=policy.policy_id if policy else None,
                        related_policy_name=policy.name if policy else None,
                    ),
                )
            )
        await self._save_nat_report_use_case().execute(
            SaveNatReportCommand(
                plan_id=plan.id,
                scope_title=plan.scope_title,
                csp_profile_id=plan.profile_id,
                vpc_id=plan.vpc_id,
                target_id=plan.target_id,
                target_name=plan.target_name,
                commit_id=batch.commit_id,
                rules=tuple(rules),
            )
        )


def _rewrite(
    rewrite: dict[str, Any] | None,
    resolver: ReportRuleValuesResolver,
    address_values: tuple[str, ...] = (),
) -> NatRewriteSnapshot | None:
    if not rewrite:
        return None
    if not address_values and (address := rewrite.get("translated_address")):
        address_values = resolver.resolve_address_values((address["id"],))
    ports = rewrite.get("translated_port")
    return NatRewriteSnapshot(
        mode=rewrite["mode"],
        address_values=address_values,
        ports=(ports["from"], ports["to"]) if ports else None,
    )


def _outcome(
    rule: NatPlanRule,
    pushed: NatPushResult | None,
    skipped: bool,
    combined_name: str | None,
) -> tuple[ReportRuleMigrationResult, str]:
    reason = rule.match.reason
    if pushed is not None:
        if pushed.succeeded:
            if rule.match.conflict:
                return ReportRuleMigrationResult.PUSHED, f"Push selected · {reason}"
            return ReportRuleMigrationResult.PUSHED, "Success"
        failure = pushed.error or (
            f"CSP returned HTTP {pushed.response.status_code}"
            if pushed.response is not None
            else "Push failed"
        )
        return ReportRuleMigrationResult.FAILED, failure
    if rule.projection.combined_into_rule_id is not None:
        combined = combined_name or str(rule.projection.combined_into_rule_id)
        return ReportRuleMigrationResult.COMBINED, f"Combined into {combined}"
    if rule.mapping_skipped:
        return (
            ReportRuleMigrationResult.SKIPPED,
            reason or "Не завершено сопоставление правила.",
        )
    if skipped:
        return (
            ReportRuleMigrationResult.SKIPPED,
            f"Пропущено по выбору пользователя · {reason}",
        )
    if rule.match.status == RuleMatchStatus.EXACT_MATCH:
        return ReportRuleMigrationResult.MATCHED, reason
    if rule.match.status == RuleMatchStatus.COVERED_MATCH:
        return ReportRuleMigrationResult.COVERED, reason
    return ReportRuleMigrationResult.ERROR, reason or "Push outcome was not recorded"
