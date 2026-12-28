from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from app.core.querying import Pagination
from app.modules.canonical.nat.domain.enums import NatAction, NatNormalizationStatus
from app.modules.canonical.nat.domain.rule import (
    CanonicalNatRule,
    CanonicalNatRuleOperand,
    CanonicalNatTranslation,
)


@dataclass(slots=True)
class CanonicalNatRuleFilters:
    stage_id: UUID | None = None
    rule_set_id: UUID | None = None
    action: NatAction | None = None
    enabled: bool | None = None
    normalization_status: NatNormalizationStatus | None = None


class CanonicalNatRuleRepositoryPort(Protocol):
    async def bulk_save(self, rules: list[CanonicalNatRule]) -> None: ...

    async def set_reverse_links(
        self, snapshot_id: UUID, links: dict[UUID, UUID]
    ) -> None: ...

    async def bulk_save_operands(
        self, operands: list[CanonicalNatRuleOperand]
    ) -> None: ...

    async def bulk_save_translations(
        self, translations: list[CanonicalNatTranslation]
    ) -> None: ...

    async def get_by_id_for_snapshot(
        self, *, canonical_snapshot_id: UUID, rule_id: UUID
    ) -> CanonicalNatRule | None: ...

    async def list_selected_ids(
        self, snapshot_id: UUID, rule_ids: tuple[UUID, ...]
    ) -> tuple[UUID, ...]: ...

    async def list_selected(
        self, snapshot_id: UUID, rule_ids: tuple[UUID, ...]
    ) -> list[CanonicalNatRule]: ...

    async def reverse_origin_ids(
        self, snapshot_id: UUID, rule_ids: list[UUID]
    ) -> set[UUID]: ...

    async def count_filtered(
        self, snapshot_id: UUID, filters: CanonicalNatRuleFilters
    ) -> int: ...

    async def list_filtered(
        self,
        snapshot_id: UUID,
        filters: CanonicalNatRuleFilters,
        pagination: Pagination,
    ) -> list[CanonicalNatRule]: ...

    async def get_operands_by_rule_ids(
        self, snapshot_id: UUID, rule_ids: list[UUID]
    ) -> list[CanonicalNatRuleOperand]: ...

    async def get_translations_by_rule_ids(
        self, snapshot_id: UUID, rule_ids: list[UUID]
    ) -> list[CanonicalNatTranslation]: ...
