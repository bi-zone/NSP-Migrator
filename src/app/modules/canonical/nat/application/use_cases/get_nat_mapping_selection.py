from collections import defaultdict
from dataclasses import dataclass, field
from uuid import UUID

from app.infrastructure.db.transactional import async_transactional
from app.modules.canonical.application.dto import CanonicalObjectDTO, CanonicalZoneDTO
from app.modules.canonical.application.mappers import object_to_dto, zone_to_dto
from app.modules.canonical.nat.application.dto import (
    CanonicalNatRuleDetailDTO,
    CanonicalNatRuleOperandHydratedDTO,
    CanonicalNatTranslationHydratedDTO,
)
from app.modules.canonical.nat.application.mappers import rule_to_dto
from app.modules.canonical.nat.application.targets import load_nat_targets
from app.modules.canonical.nat.ports.uow import CanonicalNatUoWPort
from app.modules.canonical.services.group_expansion import expand_object_groups


@dataclass(frozen=True, slots=True)
class NatMappingSelection:
    rules: tuple[CanonicalNatRuleDetailDTO, ...]
    objects: list[CanonicalObjectDTO]
    zones: list[CanonicalZoneDTO]
    interface_zone_hints: dict[UUID, str]
    reverse_origin_ids: set[UUID] = field(default_factory=set)


class GetNatMappingSelectionUseCase:
    def __init__(self, uow: CanonicalNatUoWPort) -> None:
        self.uow = uow

    @async_transactional(read_only=True)
    async def execute(
        self, snapshot_id: UUID, rule_ids: tuple[UUID, ...]
    ) -> NatMappingSelection:
        rules = await self.uow.rules.list_selected(snapshot_id, rule_ids)
        if not rules:
            return NatMappingSelection((), [], [], {})

        selected_ids = [rule.id for rule in rules]
        operands = await self.uow.rules.get_operands_by_rule_ids(
            snapshot_id, selected_ids
        )
        translations = await self.uow.rules.get_translations_by_rule_ids(
            snapshot_id, selected_ids
        )
        overrides = tuple(
            rule.egress_override_interface_id
            for rule in rules
            if rule.egress_override_interface_id is not None
        )
        targets = await load_nat_targets(
            self.uow, snapshot_id, operands, translations, extra_interface_ids=overrides
        )
        objects, parent_ids = await expand_object_groups(
            objects=self.uow.objects,
            canonical_snapshot_id=snapshot_id,
            seed_ids=set(targets.objects),
        )
        zones = await self.uow.zones.get_by_ids_for_snapshot(
            canonical_snapshot_id=snapshot_id,
            zone_ids=list(targets.zones),
        )
        interfaces = await self.uow.interfaces.get_by_ids_for_snapshot(
            canonical_snapshot_id=snapshot_id, interface_ids=list(targets.interfaces)
        )
        hinted_zones = await self.uow.zones.get_by_ids_for_snapshot(
            canonical_snapshot_id=snapshot_id,
            zone_ids=list(
                {item.zone_id for item in interfaces if item.zone_id is not None}
            ),
        )
        hint_names = {zone.id: zone.name for zone in hinted_zones}

        by_rule: dict[UUID, list[CanonicalNatRuleOperandHydratedDTO]] = defaultdict(
            list
        )
        translations_by_rule: dict[UUID, list[CanonicalNatTranslationHydratedDTO]] = (
            defaultdict(list)
        )
        for operand in operands:
            by_rule[operand.rule_id].append(targets.operand(operand))
        for translation in translations:
            translations_by_rule[translation.rule_id].append(
                targets.translation(translation)
            )
        return NatMappingSelection(
            rules=tuple(
                CanonicalNatRuleDetailDTO(
                    rule_to_dto(rule),
                    by_rule[rule.id],
                    translations_by_rule[rule.id],
                    targets.interfaces.get(rule.egress_override_interface_id)
                    if rule.egress_override_interface_id is not None
                    else None,
                )
                for rule in rules
            ),
            objects=[
                object_to_dto(obj, parent_ids=tuple(sorted(parent_ids.get(obj.id, ()))))
                for obj in objects
            ],
            zones=[zone_to_dto(zone) for zone in zones],
            reverse_origin_ids=await self.uow.rules.reverse_origin_ids(
                snapshot_id, selected_ids
            ),
            interface_zone_hints={
                item.id: hint_names[item.zone_id]
                for item in interfaces
                if item.zone_id is not None and item.zone_id in hint_names
            },
        )
