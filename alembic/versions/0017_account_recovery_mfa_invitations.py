"""add account recovery, MFA and organisation invitations"""
from alembic import op
import sqlalchemy as sa

revision = "0017_account_recovery_mfa_invitations"
down_revision = "0016_document_deduplication"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("app_user", sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("app_user", sa.Column("mfa_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("app_user", sa.Column("mfa_secret_hash", sa.String(length=64), nullable=True))
    op.add_column("app_user", sa.Column("recovery_codes_hash", sa.JSON(), nullable=True))

    op.create_table(
        "password_recovery_token",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("token_digest", sa.String(length=64), nullable=False, unique=True),
        sa.Column("expires_at", sa.Float(), nullable=False),
        sa.Column("used_at", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_password_recovery_token_user_id", "password_recovery_token", ["user_id"])

    op.create_table(
        "organization_invitation",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("role", sa.String(length=24), nullable=False),
        sa.Column("token_digest", sa.String(length=64), nullable=False, unique=True),
        sa.Column("invited_by", sa.String(length=36), nullable=False),
        sa.Column("expires_at", sa.Float(), nullable=False),
        sa.Column("revoked_at", sa.Float(), nullable=True),
        sa.Column("accepted_at", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_organization_invitation_organization_id", "organization_invitation", ["organization_id"])


def downgrade() -> None:
    op.drop_index("ix_organization_invitation_organization_id", table_name="organization_invitation")
    op.drop_table("organization_invitation")
    op.drop_index("ix_password_recovery_token_user_id", table_name="password_recovery_token")
    op.drop_table("password_recovery_token")
    op.drop_column("app_user", "recovery_codes_hash")
    op.drop_column("app_user", "mfa_secret_hash")
    op.drop_column("app_user", "mfa_enabled")
    op.drop_column("app_user", "email_verified")
