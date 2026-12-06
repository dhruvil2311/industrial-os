"""persist reviewed document extraction candidates"""
from alembic import op
import sqlalchemy as sa

revision = "0010_extraction_review"
down_revision = "0009_project_documents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "factory_document_candidate",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("document_id", sa.String(length=36), sa.ForeignKey("factory_document.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.String(length=36), sa.ForeignKey("factory_project.id", ondelete="CASCADE"), nullable=False),
        sa.Column("candidate_index", sa.Integer(), nullable=False),
        sa.Column("source_location", sa.String(length=240), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("decision", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("decided_by", sa.String(length=36), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewer_note", sa.String(length=1000), nullable=True),
        sa.UniqueConstraint("document_id", "candidate_index", name="uq_document_candidate_index"),
    )
    op.create_index("ix_factory_document_candidate_document_id", "factory_document_candidate", ["document_id"])
    op.create_index("ix_factory_document_candidate_project_id", "factory_document_candidate", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_factory_document_candidate_project_id", table_name="factory_document_candidate")
    op.drop_index("ix_factory_document_candidate_document_id", table_name="factory_document_candidate")
    op.drop_table("factory_document_candidate")
