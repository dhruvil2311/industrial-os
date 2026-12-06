"""version project inputs and retain immutable calculation snapshots"""
from alembic import op
import sqlalchemy as sa

revision = "0003_calculation_history"
down_revision = "0002_factory_projects"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("factory_project", sa.Column("input_revision", sa.Integer(), nullable=False, server_default="0"))
    op.create_table(
        "factory_calculation",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("project_id", sa.String(length=36), sa.ForeignKey("factory_project.id", ondelete="CASCADE"), nullable=False),
        sa.Column("input_revision", sa.Integer(), nullable=False),
        sa.Column("calculation_version", sa.String(length=80), nullable=False),
        sa.Column("input_snapshot", sa.JSON(), nullable=False),
        sa.Column("result_snapshot", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("project_id", "input_revision", name="uq_factory_calculation_project_revision"),
    )
    op.create_index("ix_factory_calculation_project_id", "factory_calculation", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_factory_calculation_project_id", table_name="factory_calculation")
    op.drop_table("factory_calculation")
    op.drop_column("factory_project", "input_revision")
