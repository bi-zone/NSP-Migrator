from typing import Protocol
from uuid import UUID

from app.modules.canonical.nat.domain.stage import CanonicalNatStage


class CanonicalNatStageRepositoryPort(Protocol):
    async def bulk_save(self, stages: list[CanonicalNatStage]) -> None: ...

    async def get_by_snapshot(
        self, canonical_snapshot_id: UUID
    ) -> list[CanonicalNatStage]: ...

    async def get_by_id_for_snapshot(
        self, *, canonical_snapshot_id: UUID, stage_id: UUID
    ) -> CanonicalNatStage | None: ...
