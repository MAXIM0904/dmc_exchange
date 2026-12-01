"""bitrix oauth login

Revision ID: 004_bitrix_oauth
Revises: 003_drop_lk
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa

revision = "004_bitrix_oauth"
down_revision = "003_drop_lk"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("users", "password_hash", existing_type=sa.String(length=255), nullable=True)
    op.create_table(
        "oauth_states",
        sa.Column("state_hash", sa.String(128), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "bitrix_oauth",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("access_token", sa.Text(), nullable=False),
        sa.Column("refresh_token", sa.Text(), nullable=False),
        sa.Column("access_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("client_endpoint", sa.String(512), nullable=False),
        sa.Column("member_id", sa.String(128), nullable=False),
    )
    op.create_table(
        "oauth_login_codes",
        sa.Column("code_hash", sa.String(128), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_oauth_login_codes_user_id", "oauth_login_codes", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_oauth_login_codes_user_id", table_name="oauth_login_codes")
    op.drop_table("oauth_login_codes")
    op.drop_table("bitrix_oauth")
    op.drop_table("oauth_states")
    op.execute("UPDATE users SET password_hash = '' WHERE password_hash IS NULL")
    op.alter_column("users", "password_hash", existing_type=sa.String(length=255), nullable=False)
