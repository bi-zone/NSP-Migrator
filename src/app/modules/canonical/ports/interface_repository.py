from typing import Protocol
from uuid import UUID

from app.modules.canonical.domain.interface import CanonicalInterface


class CanonicalInterfaceRepositoryPort(Protocol):
    async def bulk_save(self, interfaces: list[CanonicalInterface]) -> None: ...

    async def get_by_snapshot(
        self, canonical_snapshot_id: UUID
    ) -> list[CanonicalInterface]: ...

    async def get_by_id_for_snapshot(
        self, *, canonical_snapshot_id: UUID, interface_id: UUID
    ) -> CanonicalInterface | None: ...

    async def get_by_ids_for_snapshot(
        self, *, canonical_snapshot_id: UUID, interface_ids: list[UUID]
    ) -> list[CanonicalInterface]: ...
