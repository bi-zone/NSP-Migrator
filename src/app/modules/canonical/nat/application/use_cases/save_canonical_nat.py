"""Save vendor-neutral NAT rows within the canonical snapshot transaction."""

from collections import Counter, defaultdict
from dataclasses import replace
from uuid import UUID

from app.core.errors import DomainValidationError
from app.infrastructure.db.transactional import async_transactional
from app.modules.canonical.domain.enums import NatCoverageStatus, ObjectFamily
from app.modules.canonical.nat.application.graph import CanonicalNatGraph
from app.modules.canonical.nat.domain import enums
from app.modules.canonical.nat.domain.rule import (
    CanonicalNatRuleOperand,
    CanonicalNatTranslation,
)
from app.modules.canonical.nat.ports.uow import CanonicalNatUoWPort


class SaveCanonicalNatUseCase:
    def __init__(self, uow: CanonicalNatUoWPort) -> None:
        self.uow = uow

    @async_transactional()
    async def execute(self, snapshot_id: UUID, graph: CanonicalNatGraph) -> None:
        _validate_stages(graph)
        _validate_rules(graph)
        await self._validate_object_families(snapshot_id, graph)

        await self.uow.stages.bulk_save(
            [replace(row, canonical_snapshot_id=snapshot_id) for row in graph.stages]
        )
        await self.uow.rule_sets.bulk_save(
            [replace(row, canonical_snapshot_id=snapshot_id) for row in graph.rule_sets]
        )
        await self.uow.rule_sets.bulk_save_scopes(
            [replace(row, canonical_snapshot_id=snapshot_id) for row in graph.scopes]
        )
        await self.uow.rules.bulk_save(
            [
                replace(row, canonical_snapshot_id=snapshot_id, reverse_of_rule_id=None)
                for row in graph.rules
            ]
        )
        reverse_links = {
            row.id: row.reverse_of_rule_id
            for row in graph.rules
            if row.reverse_of_rule_id is not None
        }
        await self.uow.rules.set_reverse_links(snapshot_id, reverse_links)
        await self.uow.rules.bulk_save_operands(
            [replace(row, canonical_snapshot_id=snapshot_id) for row in graph.operands]
        )
        await self.uow.rules.bulk_save_translations(
            [
                replace(row, canonical_snapshot_id=snapshot_id)
                for row in graph.translations
            ]
        )

    async def _validate_object_families(
        self, snapshot_id: UUID, graph: CanonicalNatGraph
    ) -> None:
        expected = [
            (
                operand.target_object_id,
                ObjectFamily.SERVICE
                if operand.role == enums.NatOperandRole.SERVICE
                else ObjectFamily.ADDR,
            )
            for operand in graph.operands
        ]
        expected.extend(
            (object_id, ObjectFamily.ADDR)
            for translation in graph.translations
            for object_id in (
                translation.target_object_id,
                translation.original_address_object_id,
            )
        )
        object_ids = {object_id for object_id, _ in expected if object_id is not None}
        if not object_ids:
            return
        objects = await self.uow.objects.get_by_ids_for_snapshot(
            canonical_snapshot_id=snapshot_id, object_ids=list(object_ids)
        )
        families = {object_.id: object_.object_family for object_ in objects}
        for object_id, family in expected:
            if object_id in families and families[object_id] != family:
                raise DomainValidationError(
                    f"NAT object {object_id} must belong to family {family.value}"
                )


def _validate_stages(graph: CanonicalNatGraph) -> None:
    if graph.coverage_status == NatCoverageStatus.UNSUPPORTED and graph.stages:
        raise DomainValidationError("Unsupported NAT analysis cannot contain stages")
    sets_per_stage = Counter(row.stage_id for row in graph.rule_sets)
    for stage in graph.stages:
        if (
            stage.set_selection == enums.NatSetSelection.SINGLE
            and sets_per_stage[stage.id] != 1
        ):
            raise DomainValidationError(
                f"NAT stage {stage.stage_key} requires one rule set"
            )
    independent_stages = {
        row.id
        for row in graph.stages
        if row.rule_evaluation == enums.NatRuleEvaluation.INDEPENDENT_SIDES
    }
    independent_sets = {
        row.id for row in graph.rule_sets if row.stage_id in independent_stages
    }
    for rule in graph.rules:
        if (rule.rule_set_id in independent_sets) != (rule.match_side is not None):
            raise DomainValidationError(
                f"NAT rule {rule.rule_key} requires a match side only for independent evaluation"
            )


def _validate_rules(graph: CanonicalNatGraph) -> None:
    operands_by_rule: dict[UUID, list[CanonicalNatRuleOperand]] = defaultdict(list)
    translations_by_rule: dict[UUID, list[CanonicalNatTranslation]] = defaultdict(list)
    for operand in graph.operands:
        operands_by_rule[operand.rule_id].append(operand)
    for translation in graph.translations:
        translations_by_rule[translation.rule_id].append(translation)

    for rule in graph.rules:
        operands = operands_by_rule[rule.id]
        translations = translations_by_rule[rule.id]
        if rule.match_mode == enums.NatMatchMode.ALL and operands:
            raise DomainValidationError(
                f"NAT rule {rule.rule_key} matches all and cannot have operands"
            )
        if rule.action == enums.NatAction.NO_TRANSLATION and translations:
            raise DomainValidationError(
                f"NAT rule {rule.rule_key} cannot have translations"
            )
        if rule.normalization_status == enums.NatNormalizationStatus.RESOLVED:
            _validate_resolved_rule(
                rule.rule_key, rule.match_mode, rule.action, operands, translations
            )
        elif graph.coverage_status == NatCoverageStatus.COMPLETE:
            raise DomainValidationError(
                f"Complete NAT analysis contains unresolved rule {rule.rule_key}"
            )

    _validate_operators(graph.operands)
    _validate_fallbacks(graph.translations)


def _validate_resolved_rule(
    rule_key: str,
    match_mode: enums.NatMatchMode,
    action: enums.NatAction,
    operands: list[CanonicalNatRuleOperand],
    translations: list[CanonicalNatTranslation],
) -> None:
    if match_mode == enums.NatMatchMode.OPERANDS and not operands:
        raise DomainValidationError(f"Resolved NAT rule {rule_key} requires operands")
    if action == enums.NatAction.TRANSLATE and not any(
        row.address_mode != enums.NatAddressMode.PRESERVE
        or row.port_mode != enums.NatPortMode.PRESERVE
        for row in translations
    ):
        raise DomainValidationError(
            f"Resolved NAT rule {rule_key} requires a translation"
        )


def _validate_operators(operands: list[CanonicalNatRuleOperand]) -> None:
    operators: dict[
        tuple[UUID, int, enums.NatOperandRole], enums.NatOperandOperator
    ] = {}
    for operand in operands:
        key = (operand.rule_id, operand.clause_no, operand.role)
        if operators.setdefault(key, operand.operator) != operand.operator:
            raise DomainValidationError(
                f"NAT operand role {operand.role} has conflicting operators"
            )


def _validate_fallbacks(translations: list[CanonicalNatTranslation]) -> None:
    primary_positions: dict[tuple[UUID, enums.NatTranslationSide], int] = {}
    for row in translations:
        if row.trigger == enums.NatTranslationTrigger.ALWAYS:
            key = (row.rule_id, row.side)
            primary_positions[key] = min(
                row.position, primary_positions.get(key, row.position)
            )
    for row in translations:
        if row.trigger == enums.NatTranslationTrigger.POOL_EXHAUSTED:
            key = (row.rule_id, row.side)
            if primary_positions.get(key, row.position) >= row.position:
                raise DomainValidationError(
                    f"NAT translation {row.id} requires an earlier primary option"
                )
