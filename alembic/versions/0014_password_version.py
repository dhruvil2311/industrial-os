"""invalidate all sessions after password change"""
from alembic import op
import sqlalchemy as sa

revision = "0014_password_version"
down_revision = "0013_login_throttling"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("app_user", sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("app_user", "token_version")
