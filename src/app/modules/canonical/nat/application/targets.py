"""Batch lookup of the targets displayed with canonical NAT fields."""

from dataclasses import dataclass
from uuid import UUID

from app.modules.canonical.application.dto import (
    CanonicalInterfaceSummaryDTO,
    CanonicalObjectSummaryDTO,
    CanonicalZoneSummaryDTO,
)
from app.modules.canonical.application.mappers import (
    interface_summary_to_dto,
    object_summary_to_dto,
    zone_summary_to_dto,
)
from app.modules.canonical.nat.application.dto import (
    CanonicalNatRuleOperandHydratedDTO,
    CanonicalNatTranslationHydratedDTO,
)
from app.modules.canonical.nat.application.mappers import (
    operand_to_hydrated_dto,
    translation_to_hydrated_dto,
)
from app.modules.canonical.nat.domain.rule import (
    CanonicalNatRuleOperand,
    CanonicalNatTranslation,
)
from app.modules.canonical.nat.ports.uow import CanonicalNatUoWPort


@dataclass(slots=True)
class NatTargets:
    objects: dict[UUID, CanonicalObjectSummaryDTO]
    zones: dict[UUID, CanonicalZoneSummaryDTO]
    interfaces: dict[UUID, CanonicalInterfaceSummaryDTO]

    def operand(
        self, row: CanonicalNatRuleOperand
    ) -> CanonicalNatRuleOperandHydratedDTO:
        return operand_to_hydrated_dto(
            row,
            target_object=self.objects[row.target_object_id]
            if row.target_object_id
            else None,
            target_zone=self.zones[row.target_zone_id] if row.target_zone_id else None,
            target_interface=self.interfaces[row.target_interface_id]
            if row.target_interface_id
            else None,
        )

    def translation(
        self, row: CanonicalNatTranslation
    ) -> CanonicalNatTranslationHydratedDTO:
        return translation_to_hydrated_dto(
            row,
            target_object=self.objects[row.target_object_id]
            if row.target_object_id
            else None,
            target_interface=self.interfaces[row.target_interface_id]
            if row.target_interface_id
            else None,
            original_address_object=self.objects[row.original_address_object_id]
            if row.original_address_object_id
            else None,
        )


async def load_nat_targets(
    uow: CanonicalNatUoWPort,
    snapshot_id: UUID,
    operands: list[CanonicalNatRuleOperand],
    translations: list[CanonicalNatTranslation],
    extra_interface_ids: tuple[UUID, ...] = (),
) -> NatTargets:
    object_ids = {row.target_object_id for row in operands}
    object_ids.update(row.target_object_id for row in translations)
    object_ids.update(row.original_address_object_id for row in translations)
    zone_ids = {row.target_zone_id for row in operands}
    interface_ids = {row.target_interface_id for row in operands}
    interface_ids.update(row.target_interface_id for row in translations)

    objects = await uow.objects.get_by_ids_for_snapshot(
        canonical_snapshot_id=snapshot_id,
        object_ids=[value for value in object_ids if value is not None],
    )
    zones = await uow.zones.get_by_ids_for_snapshot(
        canonical_snapshot_id=snapshot_id,
        zone_ids=[value for value in zone_ids if value is not None],
    )
    interface_ids.update(extra_interface_ids)
    interfaces = await uow.interfaces.get_by_ids_for_snapshot(
        canonical_snapshot_id=snapshot_id,
        interface_ids=[value for value in interface_ids if value is not None],
    )
    return NatTargets(
        objects={row.id: object_summary_to_dto(row) for row in objects},
        zones={row.id: zone_summary_to_dto(row) for row in zones},
        interfaces={row.id: interface_summary_to_dto(row) for row in interfaces},
    )
