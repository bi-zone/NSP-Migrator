from uuid import UUID

from sqlalchemy import Select, and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.querying import Pagination
from app.infrastructure.db.repository import SqlAlchemyRepository
from app.modules.canonical.nat.adapters.db import rule_mappers
from app.modules.canonical.nat.adapters.db.rule_models import (
    CanonicalNatRuleModel,
    CanonicalNatRuleOperandModel,
    CanonicalNatTranslationModel,
)
from app.modules.canonical.nat.adapters.db.stage_models import (
    CanonicalNatRuleSetModel,
    CanonicalNatStageModel,
)
from app.modules.canonical.nat.domain.rule import (
    CanonicalNatRule,
    CanonicalNatRuleOperand,
    CanonicalNatTranslation,
)
from app.modules.canonical.nat.ports.rule_repository import (
    CanonicalNatRuleFilters,
    CanonicalNatRuleRepositoryPort,
)


class SQLAlchemyCanonicalNatRuleRepository(
    SqlAlchemyRepository[CanonicalNatRuleModel, UUID], CanonicalNatRuleRepositoryPort
):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, CanonicalNatRuleModel)

    async def bulk_save(self, rules: list[CanonicalNatRule]) -> None:
        if rules:
            await self.add_bulk([rule_mappers.rule_to_model(rule) for rule in rules])

    async def set_reverse_links(
        self, snapshot_id: UUID, links: dict[UUID, UUID]
    ) -> None:
        for rule_id, reverse_of_rule_id in links.items():
            await self.session.execute(
                update(CanonicalNatRuleModel)
                .where(
                    CanonicalNatRuleModel.canonical_snapshot_id == snapshot_id,
                    CanonicalNatRuleModel.id == rule_id,
                )
                .values(reverse_of_rule_id=reverse_of_rule_id)
            )

    async def bulk_save_operands(self, operands: list[CanonicalNatRuleOperand]) -> None:
        if operands:
            self.session.add_all(
                [rule_mappers.rule_operand_to_model(row) for row in operands]
            )
            await self.session.flush()

    async def bulk_save_translations(
        self, translations: list[CanonicalNatTranslation]
    ) -> None:
        if translations:
            self.session.add_all(
                [rule_mappers.translation_to_model(row) for row in translations]
            )
            await self.session.flush()

    async def get_by_id_for_snapshot(
        self, *, canonical_snapshot_id: UUID, rule_id: UUID
    ) -> CanonicalNatRule | None:
        rule = CanonicalNatRuleModel
        query = select(rule).where(
            rule.id == rule_id, rule.canonical_snapshot_id == canonical_snapshot_id
        )
        row = await self.session.scalar(query)
        return rule_mappers.rule_to_entity(row) if row is not None else None

    async def list_selected_ids(
        self, snapshot_id: UUID, rule_ids: tuple[UUID, ...]
    ) -> tuple[UUID, ...]:
        query = self._selected_query(snapshot_id, rule_ids).with_only_columns(
            CanonicalNatRuleModel.id
        )
        return tuple(await self.session.scalars(query))

    async def list_selected(
        self, snapshot_id: UUID, rule_ids: tuple[UUID, ...]
    ) -> list[CanonicalNatRule]:
        rows = await self.session.scalars(self._selected_query(snapshot_id, rule_ids))
        return [rule_mappers.rule_to_entity(row) for row in rows]

    def _selected_query(
        self, snapshot_id: UUID, rule_ids: tuple[UUID, ...]
    ) -> Select[tuple[CanonicalNatRuleModel]]:
        return self._in_evaluation_order(
            self._filtered_query(snapshot_id, CanonicalNatRuleFilters()).where(
                CanonicalNatRuleModel.id.in_(rule_ids)
            )
        )

    async def reverse_origin_ids(
        self, snapshot_id: UUID, rule_ids: list[UUID]
    ) -> set[UUID]:
        rule = CanonicalNatRuleModel
        query = select(rule.reverse_of_rule_id).where(
            rule.canonical_snapshot_id == snapshot_id,
            rule.reverse_of_rule_id.in_(rule_ids),
        )
        return {
            origin for origin in await self.session.scalars(query) if origin is not None
        }

    async def count_filtered(
        self, snapshot_id: UUID, filters: CanonicalNatRuleFilters
    ) -> int:
        query = self._filtered_query(snapshot_id, filters).with_only_columns(
            func.count(CanonicalNatRuleModel.id)
        )
        return await self.session.scalar(query) or 0

    async def list_filtered(
        self,
        snapshot_id: UUID,
        filters: CanonicalNatRuleFilters,
        pagination: Pagination,
    ) -> list[CanonicalNatRule]:
        query = (
            self._in_evaluation_order(self._filtered_query(snapshot_id, filters))
            .limit(pagination.limit)
            .offset(pagination.offset)
        )
        return [
            rule_mappers.rule_to_entity(row)
            for row in await self.session.scalars(query)
        ]

    @staticmethod
    def _in_evaluation_order(
        query: Select[tuple[CanonicalNatRuleModel]],
    ) -> Select[tuple[CanonicalNatRuleModel]]:
        return query.order_by(
            CanonicalNatStageModel.position,
            CanonicalNatRuleSetModel.selection_rank,
            CanonicalNatRuleModel.position,
            CanonicalNatRuleModel.id,
        )

    def _filtered_query(
        self, snapshot_id: UUID, filters: CanonicalNatRuleFilters
    ) -> Select[tuple[CanonicalNatRuleModel]]:
        rule = CanonicalNatRuleModel
        rule_set = CanonicalNatRuleSetModel
        stage = CanonicalNatStageModel
        query = (
            select(rule)
            .join(
                rule_set,
                and_(
                    rule_set.id == rule.rule_set_id,
                    rule_set.canonical_snapshot_id == rule.canonical_snapshot_id,
                ),
            )
            .join(
                stage,
                and_(
                    stage.id == rule_set.stage_id,
                    stage.canonical_snapshot_id == rule_set.canonical_snapshot_id,
                ),
            )
            .where(rule.canonical_snapshot_id == snapshot_id)
        )
        if filters.stage_id is not None:
            query = query.where(stage.id == filters.stage_id)
        if filters.rule_set_id is not None:
            query = query.where(rule.rule_set_id == filters.rule_set_id)
        if filters.action is not None:
            query = query.where(rule.action == filters.action.value)
        if filters.enabled is not None:
            query = query.where(rule.enabled.is_(filters.enabled))
        if filters.normalization_status is not None:
            query = query.where(
                rule.normalization_status == filters.normalization_status.value
            )
        return query

    async def get_operands_by_rule_ids(
        self, snapshot_id: UUID, rule_ids: list[UUID]
    ) -> list[CanonicalNatRuleOperand]:
        if not rule_ids:
            return []
        operand = CanonicalNatRuleOperandModel
        query = (
            select(operand)
            .where(
                operand.canonical_snapshot_id == snapshot_id,
                operand.rule_id.in_(rule_ids),
            )
            .order_by(operand.clause_no, operand.role, operand.position, operand.id)
        )
        return [
            rule_mappers.rule_operand_to_entity(row)
            for row in await self.session.scalars(query)
        ]

    async def get_translations_by_rule_ids(
        self, snapshot_id: UUID, rule_ids: list[UUID]
    ) -> list[CanonicalNatTranslation]:
        if not rule_ids:
            return []
        translation = CanonicalNatTranslationModel
        query = (
            select(translation)
            .where(
                translation.canonical_snapshot_id == snapshot_id,
                translation.rule_id.in_(rule_ids),
            )
            .order_by(translation.side, translation.position, translation.id)
        )
        return [
            rule_mappers.translation_to_entity(row)
            for row in await self.session.scalars(query)
        ]
