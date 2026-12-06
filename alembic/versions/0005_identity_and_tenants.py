"""add organization-scoped users and role based access"""
from alembic import op
import sqlalchemy as sa

revision = "0005_identity_and_tenants"
down_revision = "0004_scenario_comparisons"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "organization",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=160), nullable=False),
    )
    op.create_table(
        "app_user",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("email", sa.String(length=254), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(length=256), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False, index=True),
        sa.Column("role", sa.String(length=24), nullable=False, server_default="viewer"),
    )
    # Projects created before authentication remain in their legacy workspace.
    op.execute("INSERT INTO organization (id, name) VALUES ('local-workspace', 'Legacy local workspace')")


def downgrade() -> None:
    op.drop_table("app_user")
    op.drop_table("organization")
