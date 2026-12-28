from dataclasses import dataclass
from uuid import UUID

from app.modules.canonical.application.dto import (
    CanonicalInterfaceSummaryDTO,
    CanonicalObjectSummaryDTO,
    CanonicalZoneSummaryDTO,
    PaginationDTO,
)
from app.modules.canonical.nat.domain.enums import (
    NatAction,
    NatAddressMode,
    NatAddressSource,
    NatEgressBasis,
    NatEgressMode,
    NatEvaluationPoint,
    NatMatchMode,
    NatNormalizationStatus,
    NatOnMatch,
    NatOperandOperator,
    NatOperandRole,
    NatPacketBasis,
    NatPatBlockAssignment,
    NatPortMode,
    NatProxyArpMode,
    NatRuleEvaluation,
    NatScopeSide,
    NatSetSelection,
    NatStaticMapping,
    NatTranslationSide,
    NatTranslationTrigger,
)


@dataclass(slots=True)
class CanonicalNatStageDTO:
    id: UUID
    canonical_snapshot_id: UUID
    stage_key: str
    position: int
    evaluation_point: NatEvaluationPoint
    packet_basis: NatPacketBasis
    egress_basis: NatEgressBasis
    set_selection: NatSetSelection
    on_match: NatOnMatch
    rule_evaluation: NatRuleEvaluation


@dataclass(slots=True)
class CanonicalNatRuleSetDTO:
    id: UUID
    canonical_snapshot_id: UUID
    stage_id: UUID
    set_key: str
    selection_rank: int


@dataclass(slots=True)
class CanonicalNatRuleSetScopeDTO:
    id: UUID
    canonical_snapshot_id: UUID
    rule_set_id: UUID
    side: NatScopeSide
    interface_id: UUID | None
    zone_id: UUID | None
    routing_domain_key: str | None


@dataclass(slots=True)
class CanonicalNatRuleDTO:
    id: UUID
    canonical_snapshot_id: UUID
    rule_set_id: UUID
    rule_key: str
    position: int
    name: str
    normalization_status: NatNormalizationStatus
    match_mode: NatMatchMode
    action: NatAction
    egress_mode: NatEgressMode
    description: str | None
    enabled: bool
    egress_override_interface_id: UUID | None
    proxy_arp_mode: NatProxyArpMode | None
    reverse_of_rule_id: UUID | None
    match_side: NatTranslationSide | None
    dns_rewrite: bool


@dataclass(slots=True)
class CanonicalNatRuleOperandDTO:
    id: UUID
    canonical_snapshot_id: UUID
    rule_id: UUID
    clause_no: int
    role: NatOperandRole
    position: int
    operator: NatOperandOperator
    target_object_id: UUID | None
    target_zone_id: UUID | None
    target_interface_id: UUID | None
    protocol_number: int | None
    ip_version: int | None
    port_from: int | None
    port_to: int | None
    interface_ip_version: int | None


@dataclass(slots=True)
class CanonicalNatTranslationDTO:
    id: UUID
    canonical_snapshot_id: UUID
    rule_id: UUID
    side: NatTranslationSide
    position: int
    trigger: NatTranslationTrigger
    address_mode: NatAddressMode
    address_source: NatAddressSource
    port_mode: NatPortMode
    target_object_id: UUID | None
    target_interface_id: UUID | None
    original_address_object_id: UUID | None
    fixed_port: int | None
    port_offset: int | None
    allocate_port_from: int | None
    allocate_port_to: int | None
    interface_ip_version: int | None
    static_mapping: NatStaticMapping | None
    pat_round_robin: bool
    pat_extended: bool
    pat_flat: bool
    pat_include_reserve: bool
    pat_block_assignment: NatPatBlockAssignment | None
    pat_block_size: int | None
    pat_max_blocks_per_host: int | None
    pat_block_allocation: bool


@dataclass(slots=True)
class CanonicalNatRuleSetDetailDTO:
    rule_set: CanonicalNatRuleSetDTO
    scopes: list[CanonicalNatRuleSetScopeDTO]


@dataclass(slots=True)
class CanonicalNatRuleOperandHydratedDTO(CanonicalNatRuleOperandDTO):
    target_object: CanonicalObjectSummaryDTO | None
    target_zone: CanonicalZoneSummaryDTO | None
    target_interface: CanonicalInterfaceSummaryDTO | None


@dataclass(slots=True)
class CanonicalNatTranslationHydratedDTO(CanonicalNatTranslationDTO):
    target_object: CanonicalObjectSummaryDTO | None
    target_interface: CanonicalInterfaceSummaryDTO | None
    original_address_object: CanonicalObjectSummaryDTO | None


@dataclass(slots=True)
class CanonicalNatRuleListItemDTO(CanonicalNatRuleDTO):
    operands: list[CanonicalNatRuleOperandDTO]
    translations: list[CanonicalNatTranslationDTO]


@dataclass(slots=True)
class CanonicalNatRulesDTO:
    rules: list[CanonicalNatRuleListItemDTO]
    pagination: PaginationDTO


@dataclass(slots=True)
class CanonicalNatRuleDetailDTO:
    rule: CanonicalNatRuleDTO
    operands: list[CanonicalNatRuleOperandHydratedDTO]
    translations: list[CanonicalNatTranslationHydratedDTO]
    egress_override_interface: CanonicalInterfaceSummaryDTO | None = None
