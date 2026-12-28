from app.modules.reports.domain.value_objects import (
    NatReportDetails,
    NatRewriteSnapshot,
)


def format_nat_rewrite(rewrite: NatRewriteSnapshot | None) -> str:
    if rewrite is None:
        return "-"
    parts = [rewrite.mode.replace("_", " ")]
    parts.extend(rewrite.address_values)
    if rewrite.ports is not None:
        first, last = rewrite.ports
        ports = str(first) if first == last else f"{first}–{last}"
        parts.append(f"ports {ports}")
    return " · ".join(parts)


def format_related_nat_policy(details: NatReportDetails) -> str:
    if details.related_policy_id is not None:
        return f"{details.related_policy_name or 'CSP policy'} (#{details.related_policy_id})"
    if details.combined_into_rule_id is not None:
        name = details.combined_into_name or str(details.combined_into_rule_id)
        return f"Combined into {name}"
    return ""
