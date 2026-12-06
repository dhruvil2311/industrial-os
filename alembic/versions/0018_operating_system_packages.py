"""persist encrypted operating-system packages"""
from alembic import op
import sqlalchemy as sa

revision = "0018_operating_system_packages"
down_revision = "0017_account_recovery_mfa_invitations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "factory_operating_system_generation",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("factory_project.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("generation_revision", sa.Integer(), nullable=False),
        sa.Column("source_draft_revision", sa.Integer(), nullable=False),
        sa.Column("source_input_revision", sa.Integer(), nullable=False),
        sa.Column("source_energy_revision", sa.Integer(), nullable=True),
        sa.Column("source_lifecycle_revision", sa.Integer(), nullable=True),
        sa.Column("result_snapshot", sa.JSON(), nullable=False),
        sa.Column("artifact_sha256", sa.String(length=64), nullable=False),
        sa.Column("artifact_blob", sa.LargeBinary(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint(
            "project_id", "generation_revision",
            name="uq_factory_os_generation_project_revision",
        ),
    )
    op.create_index(
        "ix_factory_operating_system_generation_project_id",
        "factory_operating_system_generation",
        ["project_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_factory_operating_system_generation_project_id",
        table_name="factory_operating_system_generation",
    )
    op.drop_table("factory_operating_system_generation")
