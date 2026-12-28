"""Add canonical NAT tables and snapshot coverage."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261118_0001"
down_revision = "20260907_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "canonical_snapshot",
        sa.Column("nat_coverage_status", sa.String(32), nullable=True),
    )
    op.create_check_constraint(
        "ck_canonical_snapshot_nat_coverage",
        "canonical_snapshot",
        "nat_coverage_status IN ('complete', 'partial', 'unsupported')",
    )
    op.create_unique_constraint(
        "uq_canonical_object_snapshot_id",
        "canonical_object",
        ["canonical_snapshot_id", "id"],
    )
    op.create_unique_constraint(
        "uq_canonical_zone_snapshot_id",
        "canonical_zone",
        ["canonical_snapshot_id", "id"],
    )
    op.create_table(
        "canonical_interface",
        sa.Column("canonical_snapshot_id", sa.UUID(), nullable=False),
        sa.Column("interface_key", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("hardware_name", sa.String(length=255), nullable=True),
        sa.Column("addresses", postgresql.ARRAY(postgresql.INET()), nullable=False),
        sa.Column("zone_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "zone_id"],
            ["canonical_zone.canonical_snapshot_id", "canonical_zone.id"],
            name="fk_interface_zone_id",
            ondelete="NO ACTION",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id"], ["canonical_snapshot.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("canonical_snapshot_id", "id", name="uq_interface_id"),
        sa.UniqueConstraint(
            "canonical_snapshot_id", "interface_key", name="uq_interface_interface_key"
        ),
    )
    op.create_table(
        "canonical_nat_stage",
        sa.Column("canonical_snapshot_id", sa.UUID(), nullable=False),
        sa.Column("stage_key", sa.String(length=255), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("evaluation_point", sa.String(length=32), nullable=False),
        sa.Column("packet_basis", sa.String(length=32), nullable=False),
        sa.Column("egress_basis", sa.String(length=32), nullable=False),
        sa.Column("set_selection", sa.String(length=32), nullable=False),
        sa.Column("on_match", sa.String(length=32), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint(
            "egress_basis IN ('original_route', 'current_route', 'unavailable')",
            name="ck_nat_stage_egress_basis_value",
        ),
        sa.CheckConstraint(
            "evaluation_point IN ('combined', 'before_route', 'after_route_before_policy', 'after_policy')",
            name="ck_nat_stage_evaluation_point_value",
        ),
        sa.CheckConstraint(
            "on_match IN ('next_stage', 'next_evaluation_point', 'finish_nat')",
            name="ck_nat_stage_on_match_value",
        ),
        sa.CheckConstraint(
            "packet_basis IN ('original', 'stage_input')",
            name="ck_nat_stage_packet_basis_value",
        ),
        sa.CheckConstraint(
            "set_selection IN ('single', 'first_matching_scope')",
            name="ck_nat_stage_set_selection_value",
        ),
        sa.CheckConstraint("position >= 0", name="ck_nat_stage_position"),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id"], ["canonical_snapshot.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("canonical_snapshot_id", "id", name="uq_nat_stage_id"),
        sa.UniqueConstraint(
            "canonical_snapshot_id", "position", name="uq_nat_stage_position"
        ),
        sa.UniqueConstraint(
            "canonical_snapshot_id", "stage_key", name="uq_nat_stage_stage_key"
        ),
    )
    op.create_table(
        "canonical_nat_rule_set",
        sa.Column("canonical_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("stage_id", sa.Uuid(), nullable=False),
        sa.Column("set_key", sa.String(length=255), nullable=False),
        sa.Column("selection_rank", sa.Integer(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint("selection_rank >= 0", name="ck_nat_rule_set_rank"),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "stage_id"],
            ["canonical_nat_stage.canonical_snapshot_id", "canonical_nat_stage.id"],
            name="fk_nat_rule_set_stage_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("canonical_snapshot_id", "id", name="uq_nat_rule_set_id"),
        sa.UniqueConstraint(
            "canonical_snapshot_id",
            "stage_id",
            "selection_rank",
            name="uq_nat_rule_set_selection_rank",
        ),
        sa.UniqueConstraint(
            "canonical_snapshot_id",
            "stage_id",
            "set_key",
            name="uq_nat_rule_set_set_key",
        ),
    )
    op.create_table(
        "canonical_nat_rule_set_scope",
        sa.Column("canonical_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("rule_set_id", sa.Uuid(), nullable=False),
        sa.Column("side", sa.String(length=32), nullable=False),
        sa.Column("interface_id", sa.Uuid(), nullable=True),
        sa.Column("zone_id", sa.Uuid(), nullable=True),
        sa.Column("routing_domain_key", sa.String(length=255), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint(
            "side IN ('ingress', 'egress')", name="ck_nat_rule_set_scope_side_value"
        ),
        sa.CheckConstraint(
            "num_nonnulls(interface_id, zone_id, routing_domain_key) = 1",
            name="ck_nat_rule_set_scope_selector",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "interface_id"],
            ["canonical_interface.canonical_snapshot_id", "canonical_interface.id"],
            name="fk_nat_rule_set_scope_interface_id",
            ondelete="NO ACTION",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "rule_set_id"],
            [
                "canonical_nat_rule_set.canonical_snapshot_id",
                "canonical_nat_rule_set.id",
            ],
            name="fk_nat_rule_set_scope_rule_set_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "zone_id"],
            ["canonical_zone.canonical_snapshot_id", "canonical_zone.id"],
            name="fk_nat_rule_set_scope_zone_id",
            ondelete="NO ACTION",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_nat_rule_set_scope_owner",
        "canonical_nat_rule_set_scope",
        ["canonical_snapshot_id", "rule_set_id"],
        unique=False,
    )
    op.create_table(
        "canonical_nat_rule",
        sa.Column("canonical_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("rule_set_id", sa.Uuid(), nullable=False),
        sa.Column("rule_key", sa.String(length=255), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("normalization_status", sa.String(length=32), nullable=False),
        sa.Column("match_mode", sa.String(length=32), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("egress_mode", sa.String(length=32), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("egress_override_interface_id", sa.Uuid(), nullable=True),
        sa.Column("proxy_arp_mode", sa.String(length=32), nullable=True),
        sa.Column("reverse_of_rule_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint(
            "(egress_mode = 'override') = (egress_override_interface_id IS NOT NULL)",
            name="ck_nat_rule_egress_override",
        ),
        sa.CheckConstraint(
            "action IN ('translate', 'no_translation')", name="ck_nat_rule_action_value"
        ),
        sa.CheckConstraint(
            "egress_mode IN ('routed', 'override')",
            name="ck_nat_rule_egress_mode_value",
        ),
        sa.CheckConstraint(
            "match_mode IN ('all', 'operands')", name="ck_nat_rule_match_mode_value"
        ),
        sa.CheckConstraint(
            "normalization_status IN ('resolved', 'unresolved')",
            name="ck_nat_rule_normalization_status_value",
        ),
        sa.CheckConstraint(
            "proxy_arp_mode IN ('enabled', 'disabled')",
            name="ck_nat_rule_proxy_arp_mode_value",
        ),
        sa.CheckConstraint("position >= 0", name="ck_nat_rule_position"),
        sa.CheckConstraint(
            "reverse_of_rule_id <> id", name="ck_nat_rule_reverse_other"
        ),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "egress_override_interface_id"],
            ["canonical_interface.canonical_snapshot_id", "canonical_interface.id"],
            name="fk_nat_rule_egress_override_interface_id",
            ondelete="NO ACTION",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "reverse_of_rule_id"],
            ["canonical_nat_rule.canonical_snapshot_id", "canonical_nat_rule.id"],
            name="fk_nat_rule_reverse_of_rule_id",
            ondelete="NO ACTION",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "rule_set_id"],
            [
                "canonical_nat_rule_set.canonical_snapshot_id",
                "canonical_nat_rule_set.id",
            ],
            name="fk_nat_rule_rule_set_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("canonical_snapshot_id", "id", name="uq_nat_rule_id"),
        sa.UniqueConstraint(
            "canonical_snapshot_id", "rule_key", name="uq_nat_rule_rule_key"
        ),
        sa.UniqueConstraint(
            "canonical_snapshot_id",
            "rule_set_id",
            "position",
            name="uq_nat_rule_position",
        ),
    )
    op.create_table(
        "canonical_nat_rule_operand",
        sa.Column("canonical_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("rule_id", sa.Uuid(), nullable=False),
        sa.Column("clause_no", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("operator", sa.String(length=32), nullable=False),
        sa.Column("target_object_id", sa.Uuid(), nullable=True),
        sa.Column("target_zone_id", sa.Uuid(), nullable=True),
        sa.Column("target_interface_id", sa.Uuid(), nullable=True),
        sa.Column("protocol_number", sa.SmallInteger(), nullable=True),
        sa.Column("ip_version", sa.SmallInteger(), nullable=True),
        sa.Column("port_from", sa.Integer(), nullable=True),
        sa.Column("port_to", sa.Integer(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint(
            "operator IN ('in', 'not_in')", name="ck_nat_rule_operand_operator_value"
        ),
        sa.CheckConstraint(
            "role IN ('src_object', 'dst_object', 'service', "
            "'ingress_zone', 'routed_egress_zone', 'ingress_interface', 'routed_egress_interface', "
            "'protocol', 'ip_version', 'src_port', 'dst_port')",
            name="ck_nat_rule_operand_role_value",
        ),
        sa.CheckConstraint(
            """CASE
                WHEN role IN ('src_object', 'dst_object', 'service')
                    THEN target_object_id IS NOT NULL
                WHEN role IN ('ingress_zone', 'routed_egress_zone')
                    THEN target_zone_id IS NOT NULL
                WHEN role IN ('ingress_interface', 'routed_egress_interface')
                    THEN target_interface_id IS NOT NULL
                WHEN role = 'protocol' THEN protocol_number IS NOT NULL
                WHEN role = 'ip_version' THEN ip_version IS NOT NULL
                WHEN role IN ('src_port', 'dst_port') THEN port_from IS NOT NULL
                ELSE FALSE
            END""",
            name="ck_nat_rule_operand_role_target",
        ),
        sa.CheckConstraint(
            "(port_from IS NULL AND port_to IS NULL) OR "
            "(port_from IS NOT NULL AND port_to IS NOT NULL AND "
            "0 <= port_from AND port_from <= port_to AND port_to <= 65535)",
            name="ck_nat_rule_operand_port_range",
        ),
        sa.CheckConstraint(
            "ip_version IN (4, 6)", name="ck_nat_rule_operand_ip_version"
        ),
        sa.CheckConstraint(
            "num_nonnulls(target_object_id, target_zone_id, target_interface_id, "
            "protocol_number, ip_version, port_from) = 1",
            name="ck_nat_rule_operand_single_value",
        ),
        sa.CheckConstraint(
            "position >= 0 AND clause_no >= 0", name="ck_nat_rule_operand_position"
        ),
        sa.CheckConstraint(
            "protocol_number BETWEEN 0 AND 255", name="ck_nat_rule_operand_protocol"
        ),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "rule_id"],
            ["canonical_nat_rule.canonical_snapshot_id", "canonical_nat_rule.id"],
            name="fk_nat_rule_operand_rule_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "target_interface_id"],
            ["canonical_interface.canonical_snapshot_id", "canonical_interface.id"],
            name="fk_nat_rule_operand_target_interface_id",
            ondelete="NO ACTION",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "target_object_id"],
            ["canonical_object.canonical_snapshot_id", "canonical_object.id"],
            name="fk_nat_rule_operand_target_object_id",
            ondelete="NO ACTION",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "target_zone_id"],
            ["canonical_zone.canonical_snapshot_id", "canonical_zone.id"],
            name="fk_nat_rule_operand_target_zone_id",
            ondelete="NO ACTION",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "canonical_snapshot_id",
            "rule_id",
            "clause_no",
            "role",
            "position",
            name="uq_nat_rule_operand_position",
        ),
    )
    op.create_table(
        "canonical_nat_translation",
        sa.Column("canonical_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("rule_id", sa.Uuid(), nullable=False),
        sa.Column("side", sa.String(length=32), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("trigger", sa.String(length=32), nullable=False),
        sa.Column("address_mode", sa.String(length=32), nullable=False),
        sa.Column("address_source", sa.String(length=32), nullable=False),
        sa.Column("port_mode", sa.String(length=32), nullable=False),
        sa.Column("target_object_id", sa.Uuid(), nullable=True),
        sa.Column("target_interface_id", sa.Uuid(), nullable=True),
        sa.Column("original_address_object_id", sa.Uuid(), nullable=True),
        sa.Column("fixed_port", sa.Integer(), nullable=True),
        sa.Column("port_offset", sa.Integer(), nullable=True),
        sa.Column("allocate_port_from", sa.Integer(), nullable=True),
        sa.Column("allocate_port_to", sa.Integer(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint(
            "(address_mode = 'preserve') = (address_source = 'none') AND "
            "(address_source IN ('object', 'pool')) = (target_object_id IS NOT NULL) AND "
            "(address_source = 'interface') = (target_interface_id IS NOT NULL) AND "
            "(original_address_object_id IS NULL OR address_mode = 'static')",
            name="ck_nat_translation_address_target",
        ),
        sa.CheckConstraint(
            "(allocate_port_from IS NULL AND allocate_port_to IS NULL) OR "
            "(port_mode = 'allocate' AND allocate_port_from IS NOT NULL AND allocate_port_to IS NOT NULL "
            "AND 0 <= allocate_port_from AND allocate_port_from <= allocate_port_to "
            "AND allocate_port_to <= 65535)",
            name="ck_nat_translation_allocate_range",
        ),
        sa.CheckConstraint(
            "(port_mode = 'fixed') = (fixed_port IS NOT NULL) AND "
            "(port_mode = 'offset') = (port_offset IS NOT NULL) AND "
            "(fixed_port IS NULL OR fixed_port BETWEEN 0 AND 65535) AND "
            "(port_offset IS NULL OR port_offset BETWEEN -65535 AND 65535)",
            name="ck_nat_translation_port_parameters",
        ),
        sa.CheckConstraint(
            "address_mode IN ('preserve', 'static', 'dynamic')",
            name="ck_nat_translation_address_mode_value",
        ),
        sa.CheckConstraint(
            "address_source IN ('none', 'object', 'pool', 'interface', 'ingress_interface', 'routed_egress_interface')",
            name="ck_nat_translation_address_source_value",
        ),
        sa.CheckConstraint(
            "port_mode IN ('preserve', 'fixed', 'offset', 'allocate')",
            name="ck_nat_translation_port_mode_value",
        ),
        sa.CheckConstraint(
            "side IN ('source', 'destination')", name="ck_nat_translation_side_value"
        ),
        sa.CheckConstraint(
            "trigger IN ('always', 'pool_exhausted')",
            name="ck_nat_translation_trigger_value",
        ),
        sa.CheckConstraint("position >= 0", name="ck_nat_translation_position"),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "original_address_object_id"],
            ["canonical_object.canonical_snapshot_id", "canonical_object.id"],
            name="fk_nat_translation_original_address_object_id",
            ondelete="NO ACTION",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "rule_id"],
            ["canonical_nat_rule.canonical_snapshot_id", "canonical_nat_rule.id"],
            name="fk_nat_translation_rule_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "target_interface_id"],
            ["canonical_interface.canonical_snapshot_id", "canonical_interface.id"],
            name="fk_nat_translation_target_interface_id",
            ondelete="NO ACTION",
        ),
        sa.ForeignKeyConstraint(
            ["canonical_snapshot_id", "target_object_id"],
            ["canonical_object.canonical_snapshot_id", "canonical_object.id"],
            name="fk_nat_translation_target_object_id",
            ondelete="NO ACTION",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "canonical_snapshot_id",
            "rule_id",
            "side",
            "position",
            name="uq_nat_translation_position",
        ),
    )


def downgrade() -> None:
    op.drop_table("canonical_nat_translation")
    op.drop_table("canonical_nat_rule_operand")
    op.drop_table("canonical_nat_rule")
    op.drop_table("canonical_nat_rule_set_scope")
    op.drop_table("canonical_nat_rule_set")
    op.drop_table("canonical_nat_stage")
    op.drop_table("canonical_interface")
    op.drop_constraint(
        "uq_canonical_zone_snapshot_id", "canonical_zone", type_="unique"
    )
    op.drop_constraint(
        "uq_canonical_object_snapshot_id", "canonical_object", type_="unique"
    )
    op.drop_constraint(
        "ck_canonical_snapshot_nat_coverage", "canonical_snapshot", type_="check"
    )
    op.drop_column("canonical_snapshot", "nat_coverage_status")
