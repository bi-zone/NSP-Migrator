from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.db.repository import SqlAlchemyRepository
from app.modules.canonical.nat.adapters.db.stage_mappers import (
    rule_set_scope_to_entity,
    rule_set_scope_to_model,
    rule_set_to_entity,
    rule_set_to_model,
)
from app.modules.canonical.nat.adapters.db.stage_models import (
    CanonicalNatRuleSetModel,
    CanonicalNatRuleSetScopeModel,
    CanonicalNatStageModel,
)
from app.modules.canonical.nat.domain.stage import (
    CanonicalNatRuleSet,
    CanonicalNatRuleSetScope,
)
from app.modules.canonical.nat.ports.rule_set_repository import (
    CanonicalNatRuleSetRepositoryPort,
)


class SQLAlchemyCanonicalNatRuleSetRepository(
    SqlAlchemyRepository[CanonicalNatRuleSetModel, UUID],
    CanonicalNatRuleSetRepositoryPort,
):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, CanonicalNatRuleSetModel)

    async def bulk_save(self, rule_sets: list[CanonicalNatRuleSet]) -> None:
        if rule_sets:
            await self.add_bulk([rule_set_to_model(entity) for entity in rule_sets])

    async def get_by_snapshot(
        self, canonical_snapshot_id: UUID, *, stage_id: UUID | None = None
    ) -> list[CanonicalNatRuleSet]:
        query = (
            select(CanonicalNatRuleSetModel)
            .join(
                CanonicalNatStageModel,
                and_(
                    CanonicalNatStageModel.id == CanonicalNatRuleSetModel.stage_id,
                    CanonicalNatStageModel.canonical_snapshot_id
                    == CanonicalNatRuleSetModel.canonical_snapshot_id,
                ),
            )
            .where(
                CanonicalNatRuleSetModel.canonical_snapshot_id == canonical_snapshot_id
            )
            .order_by(
                CanonicalNatStageModel.position,
                CanonicalNatRuleSetModel.selection_rank,
                CanonicalNatRuleSetModel.id,
            )
        )
        if stage_id is not None:
            query = query.where(CanonicalNatRuleSetModel.stage_id == stage_id)
        return [rule_set_to_entity(row) for row in await self.session.scalars(query)]

    async def get_by_id_for_snapshot(
        self, *, canonical_snapshot_id: UUID, rule_set_id: UUID
    ) -> CanonicalNatRuleSet | None:
        query = select(CanonicalNatRuleSetModel).where(
            CanonicalNatRuleSetModel.canonical_snapshot_id == canonical_snapshot_id,
            CanonicalNatRuleSetModel.id == rule_set_id,
        )
        row = await self.session.scalar(query)
        return rule_set_to_entity(row) if row is not None else None

    async def bulk_save_scopes(self, scopes: list[CanonicalNatRuleSetScope]) -> None:
        self.session.add_all([rule_set_scope_to_model(scope) for scope in scopes])
        await self.session.flush()

    async def get_scopes_by_rule_set(
        self, *, canonical_snapshot_id: UUID, rule_set_id: UUID
    ) -> list[CanonicalNatRuleSetScope]:
        scope = CanonicalNatRuleSetScopeModel
        query = (
            select(scope)
            .where(
                scope.canonical_snapshot_id == canonical_snapshot_id,
                scope.rule_set_id == rule_set_id,
            )
            .order_by(scope.side, scope.id)
        )
        return [
            rule_set_scope_to_entity(row) for row in await self.session.scalars(query)
        ]
