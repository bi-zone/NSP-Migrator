"""Preserve ordered NAT sections and ASA translation semantics."""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "20261118_0002"
down_revision = "20261118_0001"
branch_labels = None
depends_on = None

_COLUMNS: dict[str, tuple[sa.Column[Any], ...]] = {
    "canonical_nat_stage": (
        sa.Column(
            "rule_evaluation",
            sa.String(32),
            nullable=False,
            server_default="first_match",
        ),
    ),
    "canonical_nat_rule": (
        sa.Column("match_side", sa.String(32)),
        sa.Column(
            "dns_rewrite", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    ),
    "canonical_nat_rule_operand": (
        sa.Column("interface_ip_version", sa.SmallInteger()),
    ),
    "canonical_nat_translation": (
        sa.Column("pat_block_assignment", sa.String(32)),
        sa.Column("pat_block_size", sa.SmallInteger()),
        sa.Column("pat_max_blocks_per_host", sa.SmallInteger()),
        sa.Column("interface_ip_version", sa.SmallInteger()),
        sa.Column("static_mapping", sa.String(32)),
        sa.Column(
            "pat_round_robin", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column(
            "pat_extended", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("pat_flat", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "pat_include_reserve",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "pat_block_allocation",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    ),
}
_CHECKS = (
    (
        "canonical_nat_translation",
        "ck_nat_translation_block_assignment",
        "pat_block_assignment IN ('sequential', 'inverse', 'block-to-net')",
    ),
    (
        "canonical_nat_stage",
        "ck_nat_stage_rule_evaluation",
        "rule_evaluation IN ('first_match', 'independent_sides')",
    ),
    (
        "canonical_nat_rule",
        "ck_nat_rule_match_side",
        "match_side IN ('source', 'destination')",
    ),
    (
        "canonical_nat_rule_operand",
        "ck_nat_rule_operand_interface_ip",
        "(interface_ip_version IS NOT NULL) = (role IN ('src_interface_address', 'dst_interface_address')) "
        "AND (interface_ip_version IS NULL OR interface_ip_version IN (4, 6))",
    ),
    (
        "canonical_nat_translation",
        "ck_nat_translation_interface_ip",
        "interface_ip_version IS NULL OR (interface_ip_version IN (4, 6) AND address_source = 'interface')",
    ),
    (
        "canonical_nat_translation",
        "ck_nat_translation_static_mapping",
        "static_mapping IS NULL OR (address_mode = 'static' AND static_mapping IN "
        "('real_to_mapped', 'mapped_to_real', 'embed_ipv4', 'extract_ipv4'))",
    ),
)
_OPERAND = "canonical_nat_rule_operand"
_ROLES = "ck_nat_rule_operand_role_value"
_ROLE_TARGET = "ck_nat_rule_operand_role_target"
_BASE_INTERFACE_ROLES = "'ingress_interface', 'routed_egress_interface'"
_ADDRESS_INTERFACE_ROLES = (
    _BASE_INTERFACE_ROLES + ", 'src_interface_address', 'dst_interface_address'"
)


def _replace_operand_checks(interface_roles: str) -> None:
    op.drop_constraint(_ROLES, _OPERAND, type_="check")
    op.drop_constraint(_ROLE_TARGET, _OPERAND, type_="check")
    op.create_check_constraint(
        _ROLES,
        _OPERAND,
        "role IN ('src_object', 'dst_object', 'service', 'ingress_zone', "
        f"'routed_egress_zone', {interface_roles}, 'protocol', 'ip_version', 'src_port', 'dst_port')",
    )
    op.create_check_constraint(
        _ROLE_TARGET,
        _OPERAND,
        f"""CASE
            WHEN role IN ('src_object', 'dst_object', 'service') THEN target_object_id IS NOT NULL
            WHEN role IN ('ingress_zone', 'routed_egress_zone') THEN target_zone_id IS NOT NULL
            WHEN role IN ({interface_roles}) THEN target_interface_id IS NOT NULL
            WHEN role = 'protocol' THEN protocol_number IS NOT NULL
            WHEN role = 'ip_version' THEN ip_version IS NOT NULL
            WHEN role IN ('src_port', 'dst_port') THEN port_from IS NOT NULL
            ELSE FALSE
        END""",
    )


def upgrade() -> None:
    for table, columns in _COLUMNS.items():
        for column in columns:
            op.add_column(table, column)
    _replace_operand_checks(_ADDRESS_INTERFACE_ROLES)
    for table, name, condition in _CHECKS:
        op.create_check_constraint(name, table, condition)


def downgrade() -> None:
    for table, name, _ in reversed(_CHECKS):
        op.drop_constraint(name, table, type_="check")
    _replace_operand_checks(_BASE_INTERFACE_ROLES)
    for table, columns in reversed(_COLUMNS.items()):
        for column in reversed(columns):
            op.drop_column(table, column.name)
