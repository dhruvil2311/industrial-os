"""support account deactivation and access-token revocation"""
from alembic import op
import sqlalchemy as sa

revision = "0011_session_revocation"
down_revision = "0010_extraction_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("app_user", sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_table(
        "revoked_access_token",
        sa.Column("token_digest", sa.String(length=64), primary_key=True),
        sa.Column("expires_at", sa.Float(), nullable=False),
        sa.Column("revoked_at", sa.Float(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("revoked_access_token")
    op.drop_column("app_user", "is_active")
