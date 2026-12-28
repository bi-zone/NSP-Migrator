from dataclasses import dataclass
from uuid import UUID

from app.infrastructure.db.transactional import async_transactional
from app.modules.canonical.application.dto import CanonicalInterfaceDTO
from app.modules.canonical.application.mappers import interface_to_dto
from app.modules.canonical.domain.exceptions import CanonicalModuleNotFoundError
from app.modules.canonical.ports.uow import CanonicalUoWPort


@dataclass(slots=True)
class GetCanonicalInterfacesQuery:
    canonical_snapshot_id: UUID


@dataclass(slots=True)
class GetCanonicalInterfaceQuery:
    canonical_snapshot_id: UUID
    interface_id: UUID


class GetCanonicalInterfacesUseCase:
    def __init__(self, uow: CanonicalUoWPort) -> None:
        self.uow = uow

    @async_transactional(read_only=True)
    async def execute(
        self, query: GetCanonicalInterfacesQuery
    ) -> list[CanonicalInterfaceDTO]:
        if await self.uow.snapshots.get_by_id(query.canonical_snapshot_id) is None:
            raise CanonicalModuleNotFoundError(
                f"Canonical snapshot not found: {query.canonical_snapshot_id}"
            )
        rows = await self.uow.interfaces.get_by_snapshot(query.canonical_snapshot_id)
        return [interface_to_dto(row) for row in rows]


class GetCanonicalInterfaceUseCase:
    def __init__(self, uow: CanonicalUoWPort) -> None:
        self.uow = uow

    @async_transactional(read_only=True)
    async def execute(self, query: GetCanonicalInterfaceQuery) -> CanonicalInterfaceDTO:
        if await self.uow.snapshots.get_by_id(query.canonical_snapshot_id) is None:
            raise CanonicalModuleNotFoundError(
                f"Canonical snapshot not found: {query.canonical_snapshot_id}"
            )
        interface = await self.uow.interfaces.get_by_id_for_snapshot(
            canonical_snapshot_id=query.canonical_snapshot_id,
            interface_id=query.interface_id,
        )
        if interface is None:
            raise CanonicalModuleNotFoundError(
                f"Canonical interface not found: {query.interface_id}"
            )
        return interface_to_dto(interface)
