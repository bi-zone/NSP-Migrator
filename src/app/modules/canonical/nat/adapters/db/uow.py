from app.infrastructure.db.uow import SQLAlchemyUnitOfWork
from app.modules.canonical.adapters.db.interface_repository import (
    SQLAlchemyCanonicalInterfaceRepository,
)
from app.modules.canonical.adapters.db.object_repository import (
    SQLAlchemyCanonicalObjectRepository,
)
from app.modules.canonical.adapters.db.snapshot_repository import (
    SQLAlchemyCanonicalSnapshotRepository,
)
from app.modules.canonical.adapters.db.zone_repository import (
    SQLAlchemyCanonicalZoneRepository,
)
from app.modules.canonical.nat.adapters.db.rule_repository import (
    SQLAlchemyCanonicalNatRuleRepository,
)
from app.modules.canonical.nat.adapters.db.rule_set_repository import (
    SQLAlchemyCanonicalNatRuleSetRepository,
)
from app.modules.canonical.nat.adapters.db.stage_repository import (
    SQLAlchemyCanonicalNatStageRepository,
)
from app.modules.canonical.nat.ports.uow import CanonicalNatUoWPort


class CanonicalNatUoW(SQLAlchemyUnitOfWork, CanonicalNatUoWPort):
    async def __aenter__(self):
        await super().__aenter__()
        if self.session is None:
            raise RuntimeError("CanonicalNatUoW session is not initialized")
        self.snapshots = SQLAlchemyCanonicalSnapshotRepository(self.session)
        self.interfaces = SQLAlchemyCanonicalInterfaceRepository(self.session)
        self.objects = SQLAlchemyCanonicalObjectRepository(self.session)
        self.zones = SQLAlchemyCanonicalZoneRepository(self.session)
        self.stages = SQLAlchemyCanonicalNatStageRepository(self.session)
        self.rule_sets = SQLAlchemyCanonicalNatRuleSetRepository(self.session)
        self.rules = SQLAlchemyCanonicalNatRuleRepository(self.session)
        return self
