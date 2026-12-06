"""persist versioned lifecycle cost and cash-flow studies"""
from alembic import op
import sqlalchemy as sa

revision = "0012_lifecycle_economics"
down_revision = "0011_session_revocation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "factory_lifecycle_study",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("project_id", sa.String(length=36), sa.ForeignKey("factory_project.id", ondelete="CASCADE"), nullable=False),
        sa.Column("study_revision", sa.Integer(), nullable=False),
        sa.Column("input_snapshot", sa.JSON(), nullable=False),
        sa.Column("result_snapshot", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("project_id", "study_revision", name="uq_factory_lifecycle_project_revision"),
    )
    op.create_index("ix_factory_lifecycle_study_project_id", "factory_lifecycle_study", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_factory_lifecycle_study_project_id", table_name="factory_lifecycle_study")
    op.drop_table("factory_lifecycle_study")
