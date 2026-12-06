"""add tenant-scoped encrypted document metadata"""
from alembic import op
import sqlalchemy as sa

revision = "0009_project_documents"
down_revision = "0008_energy_studies"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "factory_document",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("project_id", sa.String(length=36), sa.ForeignKey("factory_project.id", ondelete="CASCADE"), nullable=False),
        sa.Column("organization_id", sa.String(length=36), sa.ForeignKey("organization.id", ondelete="CASCADE"), nullable=False),
        sa.Column("original_name", sa.String(length=255), nullable=False),
        sa.Column("media_type", sa.String(length=120), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=240), nullable=False),
        sa.Column("scan_status", sa.String(length=32), nullable=False),
        sa.Column("extraction_status", sa.String(length=32), nullable=False, server_default="not_started"),
        sa.Column("uploaded_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_factory_document_project_id", "factory_document", ["project_id"])
    op.create_index("ix_factory_document_organization_id", "factory_document", ["organization_id"])


def downgrade() -> None:
    op.drop_index("ix_factory_document_organization_id", table_name="factory_document")
    op.drop_index("ix_factory_document_project_id", table_name="factory_document")
    op.drop_table("factory_document")
