from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.repository import SqlAlchemyRepository
from app.modules.canonical.adapters.db.interface_mappers import (
    interface_to_entity,
    interface_to_model,
)
from app.modules.canonical.adapters.db.interface_model import CanonicalInterfaceModel
from app.modules.canonical.domain.interface import CanonicalInterface
from app.modules.canonical.ports.interface_repository import (
    CanonicalInterfaceRepositoryPort,
)


class SQLAlchemyCanonicalInterfaceRepository(
    SqlAlchemyRepository[CanonicalInterfaceModel, UUID],
    CanonicalInterfaceRepositoryPort,
):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, CanonicalInterfaceModel)

    async def bulk_save(self, interfaces: list[CanonicalInterface]) -> None:
        if interfaces:
            await self.add_bulk([interface_to_model(entity) for entity in interfaces])

    async def get_by_snapshot(
        self, canonical_snapshot_id: UUID
    ) -> list[CanonicalInterface]:
        query = (
            select(CanonicalInterfaceModel)
            .where(
                CanonicalInterfaceModel.canonical_snapshot_id == canonical_snapshot_id
            )
            .order_by(CanonicalInterfaceModel.interface_key, CanonicalInterfaceModel.id)
        )
        return [interface_to_entity(row) for row in await self.session.scalars(query)]

    async def get_by_id_for_snapshot(
        self, *, canonical_snapshot_id: UUID, interface_id: UUID
    ) -> CanonicalInterface | None:
        query = select(CanonicalInterfaceModel).where(
            CanonicalInterfaceModel.canonical_snapshot_id == canonical_snapshot_id,
            CanonicalInterfaceModel.id == interface_id,
        )
        row = await self.session.scalar(query)
        return interface_to_entity(row) if row is not None else None

    async def get_by_ids_for_snapshot(
        self, *, canonical_snapshot_id: UUID, interface_ids: list[UUID]
    ) -> list[CanonicalInterface]:
        if not interface_ids:
            return []
        query = select(CanonicalInterfaceModel).where(
            CanonicalInterfaceModel.canonical_snapshot_id == canonical_snapshot_id,
            CanonicalInterfaceModel.id.in_(interface_ids),
        )
        return [interface_to_entity(row) for row in await self.session.scalars(query)]
