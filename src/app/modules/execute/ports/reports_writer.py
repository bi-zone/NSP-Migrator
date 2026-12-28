from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Protocol
from uuid import UUID

from app.modules.execute.domain.entities import ExecutePlanRule

if TYPE_CHECKING:
    from app.modules.execute.application.use_cases.push_nat_rules import (
        NatExecutePlan,
        NatPushBatch,
    )


class ReportsWriterPort(ABC):
    """Execute-owned seam for recording one completed plan as a report."""

    @abstractmethod
    async def save_report(
        self,
        *,
        scope_title: str,
        csp_profile_id: UUID,
        vpc_id: str,
        target_id: str,
        commit_id: int,
        plan_rules: list[ExecutePlanRule],
    ) -> None: ...


class NatReportsWriterPort(Protocol):
    async def save_report(
        self, plan: "NatExecutePlan", batch: "NatPushBatch"
    ) -> None: ...
