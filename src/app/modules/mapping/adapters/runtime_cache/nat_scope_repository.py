from dataclasses import replace
from uuid import UUID

from app.infrastructure.interfaces.cache import RuntimeCacheStorePort
from app.modules.mapping.adapters.runtime_cache.repositories import (
    NAT_SCOPE_NAMESPACE,
    RuntimeCacheMappingRepository,
    _MappingScopeCacheEntry,
)
from app.modules.mapping.domain.entities import MappingEntityResult
from app.modules.mapping.domain.nat_scope import (
    NatMappingScope,
)


class RuntimeCacheNatMappingScopeRepository(RuntimeCacheMappingRepository):
    def __init__(self, cache_store: RuntimeCacheStorePort) -> None:
        super().__init__(cache_store, namespace=NAT_SCOPE_NAMESPACE)

    async def add_nat_scope(
        self, scope: NatMappingScope, results: list[MappingEntityResult]
    ) -> None:
        if self._get_scope_entry(scope.id, touch=False) is not None:
            raise ValueError(f"Mapping scope {scope.id} already exists")
        self._set_scope_entry(
            scope.id,
            _MappingScopeCacheEntry(
                scope=scope, rules={}, results={result.id: result for result in results}
            ),
        )

    async def get_scope_by_id(
        self, scope_id: UUID, *, with_rules: bool = False
    ) -> NatMappingScope | None:
        scope = await super().get_scope_by_id(scope_id, with_rules=with_rules)
        return scope if isinstance(scope, NatMappingScope) else None

    async def list_recent_nat_scopes(
        self, *, limit: int = 50, offset: int = 0
    ) -> list[NatMappingScope]:
        scopes = await super().list_recent_scopes(limit=limit, offset=offset)
        return [scope for scope in scopes if isinstance(scope, NatMappingScope)]

    async def assign_interface_zones(
        self, scope_id: UUID, assignments: dict[UUID, tuple[int, ...]]
    ) -> None:
        entry = self._require_scope_entry(scope_id)
        if not isinstance(entry.scope, NatMappingScope):
            raise ValueError("NAT mapping scope not found")
        scope = replace(
            entry.scope,
            interface_zones=entry.scope.interface_zones | assignments,
        )
        self._set_scope_entry(scope_id, replace(entry, scope=scope))

    async def set_snat_pat_ports(
        self, scope_id: UUID, rule_id: UUID, ports: tuple[int, int] | None
    ) -> None:
        entry = self._require_scope_entry(scope_id)
        if not isinstance(entry.scope, NatMappingScope):
            raise ValueError("NAT mapping scope not found")
        scope = replace(
            entry.scope, snat_pat_ports=entry.scope.snat_pat_ports | {rule_id: ports}
        )
        self._set_scope_entry(scope_id, replace(entry, scope=scope))
