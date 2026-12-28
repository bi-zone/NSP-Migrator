from dataclasses import dataclass
from uuid import UUID

from app.infrastructure.db.transactional import async_transactional
from app.modules.canonical.domain.exceptions import CanonicalModuleNotFoundError
from app.modules.canonical.nat.application.dto import CanonicalNatRuleDetailDTO
from app.modules.canonical.nat.application.mappers import rule_to_dto
from app.modules.canonical.nat.application.targets import load_nat_targets
from app.modules.canonical.nat.ports.uow import CanonicalNatUoWPort


@dataclass(slots=True)
class GetCanonicalNatRuleQuery:
    canonical_snapshot_id: UUID
    rule_id: UUID


class GetCanonicalNatRuleUseCase:
    def __init__(self, uow: CanonicalNatUoWPort) -> None:
        self.uow = uow

    @async_transactional(read_only=True)
    async def execute(
        self, query: GetCanonicalNatRuleQuery
    ) -> CanonicalNatRuleDetailDTO:
        snapshot_id = query.canonical_snapshot_id
        if await self.uow.snapshots.get_by_id(snapshot_id) is None:
            raise CanonicalModuleNotFoundError(
                f"Canonical snapshot not found: {snapshot_id}"
            )
        rule = await self.uow.rules.get_by_id_for_snapshot(
            canonical_snapshot_id=snapshot_id, rule_id=query.rule_id
        )
        if rule is None:
            raise CanonicalModuleNotFoundError(
                f"Canonical NAT rule not found: {query.rule_id}"
            )

        operands = await self.uow.rules.get_operands_by_rule_ids(snapshot_id, [rule.id])
        translations = await self.uow.rules.get_translations_by_rule_ids(
            snapshot_id, [rule.id]
        )

        override_id = rule.egress_override_interface_id
        targets = await load_nat_targets(
            self.uow,
            snapshot_id,
            operands,
            translations,
            extra_interface_ids=(override_id,) if override_id else (),
        )
        return CanonicalNatRuleDetailDTO(
            rule=rule_to_dto(rule),
            operands=[targets.operand(row) for row in operands],
            translations=[targets.translation(row) for row in translations],
            egress_override_interface=targets.interfaces.get(override_id)
            if override_id
            else None,
        )
