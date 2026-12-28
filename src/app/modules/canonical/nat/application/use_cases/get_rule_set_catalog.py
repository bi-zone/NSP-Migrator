from dataclasses import dataclass
from uuid import UUID

from app.infrastructure.db.transactional import async_transactional
from app.modules.canonical.domain.exceptions import CanonicalModuleNotFoundError
from app.modules.canonical.nat.application.dto import (
    CanonicalNatRuleSetDetailDTO,
    CanonicalNatRuleSetDTO,
)
from app.modules.canonical.nat.application.mappers import rule_set_to_dto, scope_to_dto
from app.modules.canonical.nat.ports.uow import CanonicalNatUoWPort


@dataclass(slots=True)
class GetCanonicalNatRuleSetsQuery:
    canonical_snapshot_id: UUID
    stage_id: UUID | None = None


@dataclass(slots=True)
class GetCanonicalNatRuleSetQuery:
    canonical_snapshot_id: UUID
    rule_set_id: UUID


class GetCanonicalNatRuleSetsUseCase:
    def __init__(self, uow: CanonicalNatUoWPort) -> None:
        self.uow = uow

    @async_transactional(read_only=True)
    async def execute(
        self, query: GetCanonicalNatRuleSetsQuery
    ) -> list[CanonicalNatRuleSetDTO]:
        if await self.uow.snapshots.get_by_id(query.canonical_snapshot_id) is None:
            raise CanonicalModuleNotFoundError(
                f"Canonical snapshot not found: {query.canonical_snapshot_id}"
            )
        rows = await self.uow.rule_sets.get_by_snapshot(
            query.canonical_snapshot_id, stage_id=query.stage_id
        )
        return [rule_set_to_dto(row) for row in rows]


class GetCanonicalNatRuleSetUseCase:
    def __init__(self, uow: CanonicalNatUoWPort) -> None:
        self.uow = uow

    @async_transactional(read_only=True)
    async def execute(
        self, query: GetCanonicalNatRuleSetQuery
    ) -> CanonicalNatRuleSetDetailDTO:
        if await self.uow.snapshots.get_by_id(query.canonical_snapshot_id) is None:
            raise CanonicalModuleNotFoundError(
                f"Canonical snapshot not found: {query.canonical_snapshot_id}"
            )
        rule_set = await self.uow.rule_sets.get_by_id_for_snapshot(
            canonical_snapshot_id=query.canonical_snapshot_id,
            rule_set_id=query.rule_set_id,
        )
        if rule_set is None:
            raise CanonicalModuleNotFoundError(
                f"Canonical rule set not found: {query.rule_set_id}"
            )
        scopes = await self.uow.rule_sets.get_scopes_by_rule_set(
            canonical_snapshot_id=query.canonical_snapshot_id,
            rule_set_id=query.rule_set_id,
        )
        return CanonicalNatRuleSetDetailDTO(
            rule_set=rule_set_to_dto(rule_set),
            scopes=[scope_to_dto(scope) for scope in scopes],
        )
