from dataclasses import dataclass
from uuid import UUID

from app.modules.reports.domain.enums import (
    ReportRuleAction,
    ReportRuleMigrationResult,
)


@dataclass(frozen=True, slots=True)
class ReportEnvironmentSnapshot:
    """VPC and install-target values retained with a report."""

    project_name: str
    vpc_id: str
    target_name: str
    target_id: str


@dataclass(frozen=True, slots=True)
class NatRewriteSnapshot:
    mode: str
    address_values: tuple[str, ...] = ()
    ports: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True)
class NatReportDetails:
    source_rule_id: UUID
    nat_type: str | None
    active: bool
    placement: str
    snat: NatRewriteSnapshot | None
    dnat: NatRewriteSnapshot | None
    combined_into_rule_id: UUID | None = None
    combined_into_name: str | None = None
    related_policy_id: int | None = None
    related_policy_name: str | None = None


@dataclass(frozen=True, slots=True)
class ReportRuleSnapshot:
    """Resolved policy values and outcome before they receive report identity."""

    policy_name: str
    action: ReportRuleAction | None
    priority: int
    src_zone_names: tuple[str, ...]
    dst_zone_names: tuple[str, ...]
    src_addr_values: tuple[str, ...]
    dst_addr_values: tuple[str, ...]
    service_values: tuple[str, ...]
    migration_result: ReportRuleMigrationResult
    reason: str
    nat_details: NatReportDetails | None = None
