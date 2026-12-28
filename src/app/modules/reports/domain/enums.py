from enum import StrEnum


class ReportKind(StrEnum):
    FW = "FW"
    NAT = "NAT"


class ReportRuleAction(StrEnum):
    """Action saved with a migrated policy snapshot."""

    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    DROP = "DROP"


class ReportRuleMigrationResult(StrEnum):
    """Historical outcome recorded for one report rule."""

    PUSHED = "PUSHED"
    FAILED = "FAILED"

    MATCHED = "MATCHED"
    COVERED = "COVERED"
    ERROR = "ERROR"
    SKIPPED = "SKIPPED"
    COMBINED = "COMBINED"


FW_MIGRATION_RESULTS = (
    ReportRuleMigrationResult.PUSHED,
    ReportRuleMigrationResult.FAILED,
    ReportRuleMigrationResult.MATCHED,
    ReportRuleMigrationResult.COVERED,
    ReportRuleMigrationResult.ERROR,
)
