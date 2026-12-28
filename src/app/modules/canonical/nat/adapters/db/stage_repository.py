from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.repository import SqlAlchemyRepository
from app.modules.canonical.nat.adapters.db.stage_mappers import (
    stage_to_entity,
    stage_to_model,
)
from app.modules.canonical.nat.adapters.db.stage_models import CanonicalNatStageModel
from app.modules.canonical.nat.domain.stage import CanonicalNatStage
from app.modules.canonical.nat.ports.stage_repository import (
    CanonicalNatStageRepositoryPort,
)


class SQLAlchemyCanonicalNatStageRepository(
    SqlAlchemyRepository[CanonicalNatStageModel, UUID], CanonicalNatStageRepositoryPort
):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, CanonicalNatStageModel)

    async def bulk_save(self, stages: list[CanonicalNatStage]) -> None:
        if stages:
            await self.add_bulk([stage_to_model(entity) for entity in stages])

    async def get_by_snapshot(
        self, canonical_snapshot_id: UUID
    ) -> list[CanonicalNatStage]:
        query = (
            select(CanonicalNatStageModel)
            .where(
                CanonicalNatStageModel.canonical_snapshot_id == canonical_snapshot_id
            )
            .order_by(CanonicalNatStageModel.position, CanonicalNatStageModel.id)
        )
        return [stage_to_entity(row) for row in await self.session.scalars(query)]

    async def get_by_id_for_snapshot(
        self, *, canonical_snapshot_id: UUID, stage_id: UUID
    ) -> CanonicalNatStage | None:
        query = select(CanonicalNatStageModel).where(
            CanonicalNatStageModel.canonical_snapshot_id == canonical_snapshot_id,
            CanonicalNatStageModel.id == stage_id,
        )
        row = await self.session.scalar(query)
        return stage_to_entity(row) if row is not None else None
