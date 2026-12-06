"""persist deterministic scenario generations"""
from alembic import op
import sqlalchemy as sa

revision = "0015_scenario_generation"
down_revision = "0014_password_version"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "factory_scenario_generation",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("project_id", sa.String(length=36), sa.ForeignKey("factory_project.id", ondelete="CASCADE"), nullable=False),
        sa.Column("generation_revision", sa.Integer(), nullable=False),
        sa.Column("baseline_input_revision", sa.Integer(), nullable=False),
        sa.Column("draft_revision", sa.Integer(), nullable=False),
        sa.Column("energy_study_revision", sa.Integer(), nullable=True),
        sa.Column("request_snapshot", sa.JSON(), nullable=False),
        sa.Column("result_snapshot", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("project_id", "generation_revision", name="uq_factory_scenario_generation_project_revision"),
    )
    op.create_index("ix_factory_scenario_generation_project_id", "factory_scenario_generation", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_factory_scenario_generation_project_id", table_name="factory_scenario_generation")
    op.drop_table("factory_scenario_generation")
