from dataclasses import dataclass, field
from uuid import UUID, uuid4


@dataclass(slots=True, kw_only=True)
class CanonicalInterface:
    id: UUID = field(default_factory=uuid4)
    canonical_snapshot_id: UUID
    interface_key: str
    name: str
    hardware_name: str | None = None
    addresses: list[str] = field(default_factory=list)
    zone_id: UUID | None = None
