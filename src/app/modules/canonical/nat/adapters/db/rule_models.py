from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db.base import Base, UUIDPrimaryKeyMixin


class CanonicalNatRuleModel(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "canonical_nat_rule"
    __table_args__ = (
        UniqueConstraint("canonical_snapshot_id", "id", name="uq_nat_rule_id"),
        UniqueConstraint(
            "canonical_snapshot_id", "rule_key", name="uq_nat_rule_rule_key"
        ),
        UniqueConstraint(
            "canonical_snapshot_id",
            "rule_set_id",
            "position",
            name="uq_nat_rule_position",
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "rule_set_id"],
            [
                "canonical_nat_rule_set.canonical_snapshot_id",
                "canonical_nat_rule_set.id",
            ],
            name="fk_nat_rule_rule_set_id",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "egress_override_interface_id"],
            ["canonical_interface.canonical_snapshot_id", "canonical_interface.id"],
            name="fk_nat_rule_egress_override_interface_id",
            ondelete="NO ACTION",
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "reverse_of_rule_id"],
            ["canonical_nat_rule.canonical_snapshot_id", "canonical_nat_rule.id"],
            name="fk_nat_rule_reverse_of_rule_id",
            ondelete="NO ACTION",
        ),
        CheckConstraint("position >= 0", name="ck_nat_rule_position"),
        CheckConstraint(
            "match_side IN ('source', 'destination')", name="ck_nat_rule_match_side"
        ),
        CheckConstraint(
            "(egress_mode = 'override') = (egress_override_interface_id IS NOT NULL)",
            name="ck_nat_rule_egress_override",
        ),
        CheckConstraint("reverse_of_rule_id <> id", name="ck_nat_rule_reverse_other"),
        CheckConstraint(
            "normalization_status IN ('resolved', 'unresolved')",
            name="ck_nat_rule_normalization_status_value",
        ),
        CheckConstraint(
            "match_mode IN ('all', 'operands')", name="ck_nat_rule_match_mode_value"
        ),
        CheckConstraint(
            "action IN ('translate', 'no_translation')", name="ck_nat_rule_action_value"
        ),
        CheckConstraint(
            "egress_mode IN ('routed', 'override')",
            name="ck_nat_rule_egress_mode_value",
        ),
        CheckConstraint(
            "proxy_arp_mode IN ('enabled', 'disabled')",
            name="ck_nat_rule_proxy_arp_mode_value",
        ),
    )

    canonical_snapshot_id: Mapped[UUID] = mapped_column(nullable=False)
    rule_set_id: Mapped[UUID] = mapped_column(nullable=False)
    rule_key: Mapped[str] = mapped_column(String(255), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalization_status: Mapped[str] = mapped_column(String(32), nullable=False)
    match_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    egress_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    egress_override_interface_id: Mapped[UUID | None] = mapped_column(nullable=True)
    proxy_arp_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reverse_of_rule_id: Mapped[UUID | None] = mapped_column(nullable=True)
    match_side: Mapped[str | None] = mapped_column(String(32), nullable=True)
    dns_rewrite: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )


class CanonicalNatRuleOperandModel(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "canonical_nat_rule_operand"
    __table_args__ = (
        UniqueConstraint(
            "canonical_snapshot_id",
            "rule_id",
            "clause_no",
            "role",
            "position",
            name="uq_nat_rule_operand_position",
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "rule_id"],
            ["canonical_nat_rule.canonical_snapshot_id", "canonical_nat_rule.id"],
            name="fk_nat_rule_operand_rule_id",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "target_object_id"],
            ["canonical_object.canonical_snapshot_id", "canonical_object.id"],
            name="fk_nat_rule_operand_target_object_id",
            ondelete="NO ACTION",
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "target_zone_id"],
            ["canonical_zone.canonical_snapshot_id", "canonical_zone.id"],
            name="fk_nat_rule_operand_target_zone_id",
            ondelete="NO ACTION",
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "target_interface_id"],
            ["canonical_interface.canonical_snapshot_id", "canonical_interface.id"],
            name="fk_nat_rule_operand_target_interface_id",
            ondelete="NO ACTION",
        ),
        CheckConstraint(
            "position >= 0 AND clause_no >= 0", name="ck_nat_rule_operand_position"
        ),
        CheckConstraint(
            "num_nonnulls(target_object_id, target_zone_id, target_interface_id, "
            "protocol_number, ip_version, port_from) = 1",
            name="ck_nat_rule_operand_single_value",
        ),
        CheckConstraint(
            "role IN ('src_object', 'dst_object', 'service', "
            "'ingress_zone', 'routed_egress_zone', 'ingress_interface', 'routed_egress_interface', "
            "'src_interface_address', 'dst_interface_address', 'protocol', 'ip_version', 'src_port', 'dst_port')",
            name="ck_nat_rule_operand_role_value",
        ),
        CheckConstraint(
            """CASE
                WHEN role IN ('src_object', 'dst_object', 'service')
                    THEN target_object_id IS NOT NULL
                WHEN role IN ('ingress_zone', 'routed_egress_zone')
                    THEN target_zone_id IS NOT NULL
                WHEN role IN ('ingress_interface', 'routed_egress_interface', 'src_interface_address', 'dst_interface_address')
                    THEN target_interface_id IS NOT NULL
                WHEN role = 'protocol' THEN protocol_number IS NOT NULL
                WHEN role = 'ip_version' THEN ip_version IS NOT NULL
                WHEN role IN ('src_port', 'dst_port') THEN port_from IS NOT NULL
                ELSE FALSE
            END""",
            name="ck_nat_rule_operand_role_target",
        ),
        CheckConstraint(
            "protocol_number BETWEEN 0 AND 255", name="ck_nat_rule_operand_protocol"
        ),
        CheckConstraint("ip_version IN (4, 6)", name="ck_nat_rule_operand_ip_version"),
        CheckConstraint(
            "(interface_ip_version IS NOT NULL) = (role IN ('src_interface_address', 'dst_interface_address')) "
            "AND (interface_ip_version IS NULL OR interface_ip_version IN (4, 6))",
            name="ck_nat_rule_operand_interface_ip",
        ),
        CheckConstraint(
            "(port_from IS NULL AND port_to IS NULL) OR "
            "(port_from IS NOT NULL AND port_to IS NOT NULL AND "
            "0 <= port_from AND port_from <= port_to AND port_to <= 65535)",
            name="ck_nat_rule_operand_port_range",
        ),
        CheckConstraint(
            "operator IN ('in', 'not_in')", name="ck_nat_rule_operand_operator_value"
        ),
    )

    canonical_snapshot_id: Mapped[UUID] = mapped_column(nullable=False)
    rule_id: Mapped[UUID] = mapped_column(nullable=False)
    clause_no: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    operator: Mapped[str] = mapped_column(String(32), nullable=False)
    target_object_id: Mapped[UUID | None] = mapped_column(nullable=True)
    target_zone_id: Mapped[UUID | None] = mapped_column(nullable=True)
    target_interface_id: Mapped[UUID | None] = mapped_column(nullable=True)
    protocol_number: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    ip_version: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    port_from: Mapped[int | None] = mapped_column(Integer, nullable=True)
    port_to: Mapped[int | None] = mapped_column(Integer, nullable=True)
    interface_ip_version: Mapped[int | None] = mapped_column(
        SmallInteger, nullable=True
    )


class CanonicalNatTranslationModel(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "canonical_nat_translation"
    __table_args__ = (
        UniqueConstraint(
            "canonical_snapshot_id",
            "rule_id",
            "side",
            "position",
            name="uq_nat_translation_position",
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "rule_id"],
            ["canonical_nat_rule.canonical_snapshot_id", "canonical_nat_rule.id"],
            name="fk_nat_translation_rule_id",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "target_object_id"],
            ["canonical_object.canonical_snapshot_id", "canonical_object.id"],
            name="fk_nat_translation_target_object_id",
            ondelete="NO ACTION",
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "target_interface_id"],
            ["canonical_interface.canonical_snapshot_id", "canonical_interface.id"],
            name="fk_nat_translation_target_interface_id",
            ondelete="NO ACTION",
        ),
        ForeignKeyConstraint(
            ["canonical_snapshot_id", "original_address_object_id"],
            ["canonical_object.canonical_snapshot_id", "canonical_object.id"],
            name="fk_nat_translation_original_address_object_id",
            ondelete="NO ACTION",
        ),
        CheckConstraint("position >= 0", name="ck_nat_translation_position"),
        CheckConstraint(
            "pat_block_assignment IN ('sequential', 'inverse', 'block-to-net')",
            name="ck_nat_translation_block_assignment",
        ),
        CheckConstraint(
            "interface_ip_version IS NULL OR (interface_ip_version IN (4, 6) AND address_source = 'interface')",
            name="ck_nat_translation_interface_ip",
        ),
        CheckConstraint(
            "static_mapping IS NULL OR (address_mode = 'static' AND static_mapping IN "
            "('real_to_mapped', 'mapped_to_real', 'embed_ipv4', 'extract_ipv4'))",
            name="ck_nat_translation_static_mapping",
        ),
        CheckConstraint(
            "(address_mode = 'preserve') = (address_source = 'none') AND "
            "(address_source IN ('object', 'pool')) = (target_object_id IS NOT NULL) AND "
            "(address_source = 'interface') = (target_interface_id IS NOT NULL) AND "
            "(original_address_object_id IS NULL OR address_mode = 'static')",
            name="ck_nat_translation_address_target",
        ),
        CheckConstraint(
            "(port_mode = 'fixed') = (fixed_port IS NOT NULL) AND "
            "(port_mode = 'offset') = (port_offset IS NOT NULL) AND "
            "(fixed_port IS NULL OR fixed_port BETWEEN 0 AND 65535) AND "
            "(port_offset IS NULL OR port_offset BETWEEN -65535 AND 65535)",
            name="ck_nat_translation_port_parameters",
        ),
        CheckConstraint(
            "(allocate_port_from IS NULL AND allocate_port_to IS NULL) OR "
            "(port_mode = 'allocate' AND allocate_port_from IS NOT NULL AND allocate_port_to IS NOT NULL "
            "AND 0 <= allocate_port_from AND allocate_port_from <= allocate_port_to "
            "AND allocate_port_to <= 65535)",
            name="ck_nat_translation_allocate_range",
        ),
        CheckConstraint(
            "side IN ('source', 'destination')", name="ck_nat_translation_side_value"
        ),
        CheckConstraint(
            "trigger IN ('always', 'pool_exhausted')",
            name="ck_nat_translation_trigger_value",
        ),
        CheckConstraint(
            "address_mode IN ('preserve', 'static', 'dynamic')",
            name="ck_nat_translation_address_mode_value",
        ),
        CheckConstraint(
            "address_source IN ('none', 'object', 'pool', 'interface', 'ingress_interface', 'routed_egress_interface')",
            name="ck_nat_translation_address_source_value",
        ),
        CheckConstraint(
            "port_mode IN ('preserve', 'fixed', 'offset', 'allocate')",
            name="ck_nat_translation_port_mode_value",
        ),
    )

    canonical_snapshot_id: Mapped[UUID] = mapped_column(nullable=False)
    rule_id: Mapped[UUID] = mapped_column(nullable=False)
    side: Mapped[str] = mapped_column(String(32), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    address_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    address_source: Mapped[str] = mapped_column(String(32), nullable=False)
    port_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    target_object_id: Mapped[UUID | None] = mapped_column(nullable=True)
    target_interface_id: Mapped[UUID | None] = mapped_column(nullable=True)
    original_address_object_id: Mapped[UUID | None] = mapped_column(nullable=True)
    fixed_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    port_offset: Mapped[int | None] = mapped_column(Integer, nullable=True)
    allocate_port_from: Mapped[int | None] = mapped_column(Integer, nullable=True)
    allocate_port_to: Mapped[int | None] = mapped_column(Integer, nullable=True)
    interface_ip_version: Mapped[int | None] = mapped_column(
        SmallInteger, nullable=True
    )
    static_mapping: Mapped[str | None] = mapped_column(String(32), nullable=True)
    pat_round_robin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    pat_extended: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    pat_flat: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    pat_include_reserve: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    pat_block_assignment: Mapped[str | None] = mapped_column(String(32), nullable=True)
    pat_block_size: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    pat_max_blocks_per_host: Mapped[int | None] = mapped_column(
        SmallInteger, nullable=True
    )
    pat_block_allocation: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
