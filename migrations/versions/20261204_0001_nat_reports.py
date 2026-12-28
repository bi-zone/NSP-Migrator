"""Store NAT migration snapshots in the existing Reports tables."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261204_0001"
down_revision = "20261118_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "report",
        sa.Column("kind", sa.String(3), nullable=False, server_default="FW"),
    )
    op.create_check_constraint("report_kind_valid", "report", "kind IN ('FW', 'NAT')")
    op.add_column(
        "report_rule", sa.Column("nat_details", JSONB(none_as_null=True), nullable=True)
    )
    op.alter_column("report_rule", "action", nullable=True)
    op.create_check_constraint(
        "report_rule_has_policy_details",
        "report_rule",
        "(action IS NULL) <> (nat_details IS NULL)",
    )


def downgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM report WHERE kind = 'NAT') THEN
                RAISE EXCEPTION 'The previous schema cannot store existing NAT reports';
            END IF;
        END
        $$;
    """)
    op.drop_constraint("report_rule_has_policy_details", "report_rule", type_="check")
    op.alter_column("report_rule", "action", nullable=False)
    op.drop_column("report_rule", "nat_details")
    op.drop_constraint("report_kind_valid", "report", type_="check")
    op.drop_column("report", "kind")
