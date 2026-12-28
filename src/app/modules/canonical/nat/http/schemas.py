from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.core.fastapi.querying import PaginationResponse
from app.modules.canonical.http.schemas import (
    CanonicalInterfaceSummaryResponse,
    CanonicalObjectSummaryResponse,
    CanonicalZoneSummaryResponse,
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


class CanonicalNatStageResponse(BaseModel):
    id: UUID
    canonical_snapshot_id: UUID
    stage_key: str
    position: int
    evaluation_point: NatEvaluationPoint
    packet_basis: NatPacketBasis
    egress_basis: NatEgressBasis
    set_selection: NatSetSelection
    on_match: NatOnMatch
    rule_evaluation: NatRuleEvaluation = NatRuleEvaluation.FIRST_MATCH

    model_config = ConfigDict(from_attributes=True)


class CanonicalNatRuleSetResponse(BaseModel):
    id: UUID
    canonical_snapshot_id: UUID
    stage_id: UUID
    set_key: str
    selection_rank: int

    model_config = ConfigDict(from_attributes=True)


class CanonicalNatRuleSetScopeResponse(BaseModel):
    id: UUID
    canonical_snapshot_id: UUID
    rule_set_id: UUID
    side: NatScopeSide
    interface_id: UUID | None
    zone_id: UUID | None
    routing_domain_key: str | None

    model_config = ConfigDict(from_attributes=True)


class CanonicalNatRuleResponse(BaseModel):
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
    match_side: NatTranslationSide | None = None
    dns_rewrite: bool = False

    model_config = ConfigDict(from_attributes=True)


class CanonicalNatRuleOperandResponse(BaseModel):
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
    interface_ip_version: int | None = None

    model_config = ConfigDict(from_attributes=True)


class CanonicalNatTranslationResponse(BaseModel):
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
    interface_ip_version: int | None = None
    static_mapping: NatStaticMapping | None = None
    pat_round_robin: bool = False
    pat_extended: bool = False
    pat_flat: bool = False
    pat_include_reserve: bool = False
    pat_block_assignment: NatPatBlockAssignment | None = None
    pat_block_size: int | None = None
    pat_max_blocks_per_host: int | None = None
    pat_block_allocation: bool = False

    model_config = ConfigDict(from_attributes=True)


class CanonicalNatRuleSetDetailResponse(BaseModel):
    rule_set: CanonicalNatRuleSetResponse
    scopes: list[CanonicalNatRuleSetScopeResponse]

    model_config = ConfigDict(from_attributes=True)


class CanonicalNatRuleOperandHydratedResponse(CanonicalNatRuleOperandResponse):
    target_object: CanonicalObjectSummaryResponse | None
    target_zone: CanonicalZoneSummaryResponse | None
    target_interface: CanonicalInterfaceSummaryResponse | None


class CanonicalNatTranslationHydratedResponse(CanonicalNatTranslationResponse):
    target_object: CanonicalObjectSummaryResponse | None
    target_interface: CanonicalInterfaceSummaryResponse | None
    original_address_object: CanonicalObjectSummaryResponse | None


class CanonicalNatRuleListItemResponse(CanonicalNatRuleResponse):
    operands: list[CanonicalNatRuleOperandResponse]
    translations: list[CanonicalNatTranslationResponse]


class CanonicalNatRulesResponse(BaseModel):
    rules: list[CanonicalNatRuleListItemResponse]
    pagination: PaginationResponse

    model_config = ConfigDict(from_attributes=True)


class CanonicalNatRuleDetailResponse(BaseModel):
    rule: CanonicalNatRuleResponse
    operands: list[CanonicalNatRuleOperandHydratedResponse]
    translations: list[CanonicalNatTranslationHydratedResponse]

    model_config = ConfigDict(from_attributes=True)
