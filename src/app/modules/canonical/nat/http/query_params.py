from typing import Annotated
from uuid import UUID

from pydantic import ConfigDict, Field

from app.core.fastapi.querying import PaginationQuery
from app.modules.canonical.nat.application.use_cases.get_canonical_nat_rules import (
    GetCanonicalNatRulesQuery,
)
from app.modules.canonical.nat.domain.enums import NatAction, NatNormalizationStatus
from app.modules.canonical.nat.ports.rule_repository import CanonicalNatRuleFilters


class SnapshotNatRulesQueryParams(PaginationQuery):
    limit: Annotated[int | None, Field(ge=1, le=200)] = None
    stage_id: UUID | None = None
    rule_set_id: UUID | None = None
    action: NatAction | None = None
    enabled: bool | None = None
    normalization_status: NatNormalizationStatus | None = None

    model_config = ConfigDict(extra="forbid")

    def to_application_query(
        self, *, canonical_snapshot_id: UUID
    ) -> GetCanonicalNatRulesQuery:
        return GetCanonicalNatRulesQuery(
            canonical_snapshot_id=canonical_snapshot_id,
            pagination=self.to_pagination(),
            filters=CanonicalNatRuleFilters(
                stage_id=self.stage_id,
                rule_set_id=self.rule_set_id,
                action=self.action,
                enabled=self.enabled,
                normalization_status=self.normalization_status,
            ),
        )
