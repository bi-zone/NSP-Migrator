from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from app.modules.canonical.nat.application.dto import CanonicalNatRuleDetailDTO
from app.modules.mapping.domain.entities import MappingEntityResult
from app.modules.mapping.domain.nat_scope import NatMappingScope
from app.modules.mapping.ports.canonical_reader.schemas import CanonicalScopeEntities


@dataclass(frozen=True, slots=True)
class CanonicalNatScopeSelection:
    rules: tuple[CanonicalNatRuleDetailDTO, ...]
    entities: CanonicalScopeEntities
    interface_zone_hints: dict[UUID, str]
    reverse_origin_ids: set[UUID]


class CanonicalNatSelectionReader(Protocol):
    async def execute(
        self, snapshot_id: UUID, rule_ids: tuple[UUID, ...]
    ) -> CanonicalNatScopeSelection: ...


class NatMappingScopeRepositoryPort(Protocol):
    async def add_nat_scope(
        self, scope: NatMappingScope, results: list[MappingEntityResult]
    ) -> None: ...

    async def get_scope_by_id(self, scope_id: UUID) -> NatMappingScope | None: ...

    async def list_recent_nat_scopes(self) -> list[NatMappingScope]: ...

    async def assign_interface_zones(
        self, scope_id: UUID, assignments: dict[UUID, tuple[int, ...]]
    ) -> None: ...

    async def set_snat_pat_ports(
        self, scope_id: UUID, rule_id: UUID, ports: tuple[int, int] | None
    ) -> None: ...
