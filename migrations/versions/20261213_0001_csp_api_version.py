"""Add the controller API version to CSP profiles."""

import sqlalchemy as sa
from alembic import op

revision = "20261213_0001"
down_revision = "20261204_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "csp_profile",
        sa.Column("api_version", sa.String(6), nullable=False, server_default="26.2.0"),
    )
    op.alter_column("csp_profile", "api_version", server_default="1.7.6")


def downgrade() -> None:
    op.drop_column("csp_profile", "api_version")
