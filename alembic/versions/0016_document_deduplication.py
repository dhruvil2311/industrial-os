"""deduplicate identical project document uploads"""
from alembic import op

revision = "0016_document_deduplication"
down_revision = "0015_scenario_generation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("factory_document") as batch_op:
        batch_op.create_unique_constraint("uq_factory_document_project_sha256", ["project_id", "sha256"])


def downgrade() -> None:
    with op.batch_alter_table("factory_document") as batch_op:
        batch_op.drop_constraint("uq_factory_document_project_sha256", type_="unique")
