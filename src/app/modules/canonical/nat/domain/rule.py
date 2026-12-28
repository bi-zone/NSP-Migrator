from dataclasses import dataclass, field
from uuid import UUID, uuid4

from app.modules.canonical.nat.domain.enums import (
    NatAction,
    NatAddressMode,
    NatAddressSource,
    NatEgressMode,
    NatMatchMode,
    NatNormalizationStatus,
    NatOperandOperator,
    NatOperandRole,
    NatPatBlockAssignment,
    NatPortMode,
    NatProxyArpMode,
    NatStaticMapping,
    NatTranslationSide,
    NatTranslationTrigger,
)


@dataclass(slots=True, kw_only=True)
class CanonicalNatRule:
    id: UUID = field(default_factory=uuid4)
    canonical_snapshot_id: UUID
    rule_set_id: UUID
    rule_key: str
    position: int
    name: str
    normalization_status: NatNormalizationStatus
    match_mode: NatMatchMode
    action: NatAction
    egress_mode: NatEgressMode
    description: str | None = None
    enabled: bool = True
    egress_override_interface_id: UUID | None = None
    proxy_arp_mode: NatProxyArpMode | None = None
    reverse_of_rule_id: UUID | None = None
    match_side: NatTranslationSide | None = None
    dns_rewrite: bool = False


@dataclass(slots=True, kw_only=True)
class CanonicalNatRuleOperand:
    id: UUID = field(default_factory=uuid4)
    canonical_snapshot_id: UUID
    rule_id: UUID
    clause_no: int
    role: NatOperandRole
    position: int
    operator: NatOperandOperator
    target_object_id: UUID | None = None
    target_zone_id: UUID | None = None
    target_interface_id: UUID | None = None
    protocol_number: int | None = None
    ip_version: int | None = None
    port_from: int | None = None
    port_to: int | None = None
    interface_ip_version: int | None = None


@dataclass(slots=True, kw_only=True)
class CanonicalNatTranslation:
    id: UUID = field(default_factory=uuid4)
    canonical_snapshot_id: UUID
    rule_id: UUID
    side: NatTranslationSide
    position: int
    trigger: NatTranslationTrigger
    address_mode: NatAddressMode
    address_source: NatAddressSource
    port_mode: NatPortMode
    target_object_id: UUID | None = None
    target_interface_id: UUID | None = None
    original_address_object_id: UUID | None = None
    fixed_port: int | None = None
    port_offset: int | None = None
    allocate_port_from: int | None = None
    allocate_port_to: int | None = None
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
