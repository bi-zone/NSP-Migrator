from collections import defaultdict
from dataclasses import dataclass, field
from uuid import UUID

from app.core.querying import Pagination
from app.infrastructure.db.transactional import async_transactional
from app.modules.canonical.application.dto import PaginationDTO
from app.modules.canonical.domain.exceptions import CanonicalModuleNotFoundError
from app.modules.canonical.nat.application.dto import (
    CanonicalNatRuleOperandDTO,
    CanonicalNatRulesDTO,
    CanonicalNatTranslationDTO,
)
from app.modules.canonical.nat.application.mappers import (
    operand_to_dto,
    rule_list_item_to_dto,
    translation_to_dto,
)
from app.modules.canonical.nat.application.targets import load_nat_targets
from app.modules.canonical.nat.ports.rule_repository import CanonicalNatRuleFilters
from app.modules.canonical.nat.ports.uow import CanonicalNatUoWPort


@dataclass(slots=True)
class GetCanonicalNatRulesQuery:
    canonical_snapshot_id: UUID
    filters: CanonicalNatRuleFilters = field(default_factory=CanonicalNatRuleFilters)
    pagination: Pagination = field(default_factory=Pagination)
    hydrate_targets: bool = False


class GetCanonicalNatRulesUseCase:
    def __init__(self, uow: CanonicalNatUoWPort) -> None:
        self.uow = uow

    @async_transactional(read_only=True)
    async def execute(self, query: GetCanonicalNatRulesQuery) -> CanonicalNatRulesDTO:
        snapshot_id = query.canonical_snapshot_id
        if await self.uow.snapshots.get_by_id(snapshot_id) is None:
            raise CanonicalModuleNotFoundError(
                f"Canonical snapshot not found: {snapshot_id}"
            )
        total = await self.uow.rules.count_filtered(snapshot_id, query.filters)
        rules = await self.uow.rules.list_filtered(
            snapshot_id, query.filters, query.pagination
        )
        rule_ids = [rule.id for rule in rules]
        operands = await self.uow.rules.get_operands_by_rule_ids(snapshot_id, rule_ids)
        translations = await self.uow.rules.get_translations_by_rule_ids(
            snapshot_id, rule_ids
        )
        targets = (
            await load_nat_targets(self.uow, snapshot_id, operands, translations)
            if query.hydrate_targets and rules
            else None
        )

        operands_by_rule: dict[UUID, list[CanonicalNatRuleOperandDTO]] = defaultdict(
            list
        )
        for operand in operands:
            operands_by_rule[operand.rule_id].append(
                targets.operand(operand) if targets else operand_to_dto(operand)
            )
        translations_by_rule: dict[UUID, list[CanonicalNatTranslationDTO]] = (
            defaultdict(list)
        )
        for translation in translations:
            translations_by_rule[translation.rule_id].append(
                targets.translation(translation)
                if targets
                else translation_to_dto(translation)
            )

        return CanonicalNatRulesDTO(
            rules=[
                rule_list_item_to_dto(
                    rule,
                    operands=operands_by_rule[rule.id],
                    translations=translations_by_rule[rule.id],
                )
                for rule in rules
            ],
            pagination=PaginationDTO(
                limit=query.pagination.limit,
                offset=query.pagination.offset,
                total=total,
            ),
        )
