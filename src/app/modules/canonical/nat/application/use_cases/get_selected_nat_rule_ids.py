from uuid import UUID

from app.infrastructure.db.transactional import async_transactional
from app.modules.canonical.nat.ports.uow import CanonicalNatUoWPort


class GetSelectedNatRuleIdsUseCase:
    def __init__(self, uow: CanonicalNatUoWPort) -> None:
        self.uow = uow

    @async_transactional(read_only=True)
    async def execute(
        self, snapshot_id: UUID, rule_ids: tuple[UUID, ...]
    ) -> tuple[UUID, ...]:
        return await self.uow.rules.list_selected_ids(snapshot_id, rule_ids)
