from dataclasses import dataclass
from uuid import UUID

from app.infrastructure.db.transactional import async_transactional
from app.modules.canonical.domain.exceptions import CanonicalModuleNotFoundError
from app.modules.canonical.nat.application.dto import CanonicalNatStageDTO
from app.modules.canonical.nat.application.mappers import stage_to_dto
from app.modules.canonical.nat.ports.uow import CanonicalNatUoWPort


@dataclass(slots=True)
class GetCanonicalNatStagesQuery:
    canonical_snapshot_id: UUID


@dataclass(slots=True)
class GetCanonicalNatStageQuery:
    canonical_snapshot_id: UUID
    stage_id: UUID


class GetCanonicalNatStagesUseCase:
    def __init__(self, uow: CanonicalNatUoWPort) -> None:
        self.uow = uow

    @async_transactional(read_only=True)
    async def execute(
        self, query: GetCanonicalNatStagesQuery
    ) -> list[CanonicalNatStageDTO]:
        if await self.uow.snapshots.get_by_id(query.canonical_snapshot_id) is None:
            raise CanonicalModuleNotFoundError(
                f"Canonical snapshot not found: {query.canonical_snapshot_id}"
            )
        rows = await self.uow.stages.get_by_snapshot(query.canonical_snapshot_id)
        return [stage_to_dto(row) for row in rows]


class GetCanonicalNatStageUseCase:
    def __init__(self, uow: CanonicalNatUoWPort) -> None:
        self.uow = uow

    @async_transactional(read_only=True)
    async def execute(self, query: GetCanonicalNatStageQuery) -> CanonicalNatStageDTO:
        if await self.uow.snapshots.get_by_id(query.canonical_snapshot_id) is None:
            raise CanonicalModuleNotFoundError(
                f"Canonical snapshot not found: {query.canonical_snapshot_id}"
            )
        stage = await self.uow.stages.get_by_id_for_snapshot(
            canonical_snapshot_id=query.canonical_snapshot_id, stage_id=query.stage_id
        )
        if stage is None:
            raise CanonicalModuleNotFoundError(
                f"Canonical stage not found: {query.stage_id}"
            )
        return stage_to_dto(stage)
