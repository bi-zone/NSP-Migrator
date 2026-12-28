from app.infrastructure.interfaces.db import IAsyncUnitOfWork
from app.modules.canonical.nat.ports.rule_repository import (
    CanonicalNatRuleRepositoryPort,
)
from app.modules.canonical.nat.ports.rule_set_repository import (
    CanonicalNatRuleSetRepositoryPort,
)
from app.modules.canonical.nat.ports.stage_repository import (
    CanonicalNatStageRepositoryPort,
)
from app.modules.canonical.ports.interface_repository import (
    CanonicalInterfaceRepositoryPort,
)
from app.modules.canonical.ports.object_repository import CanonicalObjectRepositoryPort
from app.modules.canonical.ports.snapshot_repository import (
    CanonicalSnapshotRepositoryPort,
)
from app.modules.canonical.ports.zone_repository import CanonicalZoneRepositoryPort


class CanonicalNatUoWPort(IAsyncUnitOfWork):
    snapshots: CanonicalSnapshotRepositoryPort
    interfaces: CanonicalInterfaceRepositoryPort
    objects: CanonicalObjectRepositoryPort
    zones: CanonicalZoneRepositoryPort
    stages: CanonicalNatStageRepositoryPort
    rule_sets: CanonicalNatRuleSetRepositoryPort
    rules: CanonicalNatRuleRepositoryPort
