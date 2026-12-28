from __future__ import annotations

from app.infrastructure.db.transactional import async_transactional
from app.modules.trace.application.dto import (
    GetTraceForCanonicalSnapshotQuery,
    TraceRecordDTO,
)
from app.modules.trace.ports.uow import TraceUoWPort


class GetTraceForCanonicalSnapshotUseCase:
    def __init__(self, uow: TraceUoWPort) -> None:
        self.uow = uow

    @async_transactional(read_only=True)
    async def execute(
        self, query: GetTraceForCanonicalSnapshotQuery
    ) -> list[TraceRecordDTO]:
        rows = await self.uow.trace_raw_to_canonical.get_by_canonical_snapshot(
            canonical_snapshot_id=query.canonical_snapshot_id,
            canonical_kind=query.canonical_kind,
            limit=query.limit,
            offset=query.offset,
            canonical_kinds=query.canonical_kinds,
            entity_ids=query.entity_ids,
        )
        return [TraceRecordDTO.from_entity(r) for r in rows]
