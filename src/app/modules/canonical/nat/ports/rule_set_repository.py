from typing import Protocol
from uuid import UUID

from app.modules.canonical.nat.domain.stage import (
    CanonicalNatRuleSet,
    CanonicalNatRuleSetScope,
)


class CanonicalNatRuleSetRepositoryPort(Protocol):
    async def bulk_save(self, rule_sets: list[CanonicalNatRuleSet]) -> None: ...

    async def get_by_snapshot(
        self, canonical_snapshot_id: UUID, *, stage_id: UUID | None = None
    ) -> list[CanonicalNatRuleSet]: ...

    async def get_by_id_for_snapshot(
        self, *, canonical_snapshot_id: UUID, rule_set_id: UUID
    ) -> CanonicalNatRuleSet | None: ...

    async def bulk_save_scopes(
        self, scopes: list[CanonicalNatRuleSetScope]
    ) -> None: ...

    async def get_scopes_by_rule_set(
        self, *, canonical_snapshot_id: UUID, rule_set_id: UUID
    ) -> list[CanonicalNatRuleSetScope]: ...
