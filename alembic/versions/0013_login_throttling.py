"""add persistent login throttling buckets"""
from alembic import op
import sqlalchemy as sa

revision = "0013_login_throttling"
down_revision = "0012_lifecycle_economics"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "login_throttle",
        sa.Column("key_digest", sa.String(length=64), primary_key=True),
        sa.Column("failure_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failure_limit", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("window_started", sa.Float(), nullable=False),
        sa.Column("locked_until", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("login_throttle")
