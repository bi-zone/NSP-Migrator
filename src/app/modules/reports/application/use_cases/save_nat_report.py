from dataclasses import dataclass
from uuid import UUID

from app.infrastructure.db.transactional import async_transactional
from app.modules.reports.domain.entities import Report
from app.modules.reports.domain.enums import ReportKind
from app.modules.reports.domain.exceptions import ReportsModuleNotFoundError
from app.modules.reports.domain.value_objects import (
    ReportEnvironmentSnapshot,
    ReportRuleSnapshot,
)
from app.modules.reports.ports.sdwan_gateway import ReportsSDWANGatewayProviderPort
from app.modules.reports.ports.uow import ReportsUnitOfWorkPort


@dataclass(frozen=True, slots=True)
class SaveNatReportCommand:
    plan_id: UUID
    scope_title: str
    csp_profile_id: UUID
    vpc_id: str
    target_id: str
    target_name: str
    commit_id: int | None
    rules: tuple[ReportRuleSnapshot, ...]


class SaveNatReportUseCase:
    def __init__(
        self,
        uow: ReportsUnitOfWorkPort,
        sdwan_gateway_provider: ReportsSDWANGatewayProviderPort,
    ) -> None:
        self.uow = uow
        self._sdwan_gateway_provider = sdwan_gateway_provider

    async def execute(self, command: SaveNatReportCommand) -> None:
        vpcs = await self._sdwan_gateway_provider.discover_vpcs(command.csp_profile_id)
        vpc = next((item for item in vpcs if item.vpc_id == command.vpc_id), None)
        if vpc is None:
            raise ReportsModuleNotFoundError(
                f"VPC {command.vpc_id} not found for profile {command.csp_profile_id}"
            )

        await self._save(
            Report.create(
                kind=ReportKind.NAT,
                report_id=command.plan_id,
                scope_title=command.scope_title,
                csp_profile_id=command.csp_profile_id,
                commit_id=command.commit_id,
                environment=ReportEnvironmentSnapshot(
                    project_name=vpc.project_name,
                    vpc_id=command.vpc_id,
                    target_id=command.target_id,
                    target_name=command.target_name,
                ),
                rule_snapshots=command.rules,
            )
        )

    @async_transactional(read_only=False)
    async def _save(self, report: Report) -> None:
        await self.uow.reports.save_report_once(report)
