"""retain user-entered scenario comparison snapshots"""
from alembic import op
import sqlalchemy as sa

revision = "0004_scenario_comparisons"
down_revision = "0003_calculation_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "factory_scenario_comparison",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("project_id", sa.String(length=36), sa.ForeignKey("factory_project.id", ondelete="CASCADE"), nullable=False),
        sa.Column("baseline_input_revision", sa.Integer(), nullable=False),
        sa.Column("request_snapshot", sa.JSON(), nullable=False),
        sa.Column("result_snapshot", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_factory_scenario_comparison_project_id", "factory_scenario_comparison", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_factory_scenario_comparison_project_id", table_name="factory_scenario_comparison")
    op.drop_table("factory_scenario_comparison")
