"""add project draft revisions and enforce organization ownership"""
from alembic import op
import sqlalchemy as sa

revision = "0006_drafts_and_project_ownership"
down_revision = "0005_identity_and_tenants"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("factory_project", sa.Column("draft_revision", sa.Integer(), nullable=False, server_default="0"))
    op.execute(
        "INSERT INTO organization (id, name) "
        "SELECT DISTINCT p.organization_id, 'Migrated legacy organization ' || p.organization_id "
        "FROM factory_project AS p WHERE NOT EXISTS "
        "(SELECT 1 FROM organization AS o WHERE o.id = p.organization_id)"
    )
    with op.batch_alter_table("factory_project") as batch:
        batch.create_foreign_key(
            "fk_factory_project_organization",
            "organization",
            ["organization_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    op.create_table(
        "factory_draft_revision",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("project_id", sa.String(length=36), sa.ForeignKey("factory_project.id", ondelete="CASCADE"), nullable=False),
        sa.Column("draft_revision", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.String(length=40), nullable=False),
        sa.Column("draft_snapshot", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("project_id", "draft_revision", name="uq_factory_draft_project_revision"),
    )
    op.create_index("ix_factory_draft_revision_project_id", "factory_draft_revision", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_factory_draft_revision_project_id", table_name="factory_draft_revision")
    op.drop_table("factory_draft_revision")
    with op.batch_alter_table("factory_project") as batch:
        batch.drop_constraint("fk_factory_project_organization", type_="foreignkey")
    op.drop_column("factory_project", "draft_revision")
