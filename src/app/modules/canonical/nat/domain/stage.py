from dataclasses import dataclass, field
from uuid import UUID, uuid4

from app.modules.canonical.nat.domain.enums import (
    NatEgressBasis,
    NatEvaluationPoint,
    NatOnMatch,
    NatPacketBasis,
    NatRuleEvaluation,
    NatScopeSide,
    NatSetSelection,
)


@dataclass(slots=True, kw_only=True)
class CanonicalNatStage:
    id: UUID = field(default_factory=uuid4)
    canonical_snapshot_id: UUID
    stage_key: str
    position: int
    evaluation_point: NatEvaluationPoint
    packet_basis: NatPacketBasis
    egress_basis: NatEgressBasis
    set_selection: NatSetSelection
    on_match: NatOnMatch
    rule_evaluation: NatRuleEvaluation = NatRuleEvaluation.FIRST_MATCH


@dataclass(slots=True, kw_only=True)
class CanonicalNatRuleSet:
    id: UUID = field(default_factory=uuid4)
    canonical_snapshot_id: UUID
    stage_id: UUID
    set_key: str
    selection_rank: int


@dataclass(slots=True, kw_only=True)
class CanonicalNatRuleSetScope:
    id: UUID = field(default_factory=uuid4)
    canonical_snapshot_id: UUID
    rule_set_id: UUID
    side: NatScopeSide
    interface_id: UUID | None = None
    zone_id: UUID | None = None
    routing_domain_key: str | None = None
