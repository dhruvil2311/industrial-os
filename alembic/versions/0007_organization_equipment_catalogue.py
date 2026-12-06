"""add organization-owned sourced equipment catalogue"""
from alembic import op
import sqlalchemy as sa

revision = "0007_organization_equipment_catalogue"
down_revision = "0006_drafts_and_project_ownership"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "organization_equipment",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("organization_id", sa.String(length=36), sa.ForeignKey("organization.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("record", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_organization_equipment_organization_id", "organization_equipment", ["organization_id"])


def downgrade() -> None:
    op.drop_index("ix_organization_equipment_organization_id", table_name="organization_equipment")
    op.drop_table("organization_equipment")
