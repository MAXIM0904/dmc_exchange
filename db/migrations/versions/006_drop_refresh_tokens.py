"""drop stored service refresh tokens

Revision ID: 006_drop_refresh_tokens
Revises: 005_simplify_user
Create Date: 2026-12-02
"""

from alembic import op
import sqlalchemy as sa

revision = "006_drop_refresh_tokens"
down_revision = "005_simplify_user"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_used_refresh_tokens_user_id", table_name="used_refresh_tokens")
    op.drop_table("used_refresh_tokens")
    op.drop_index("ix_refresh_tokens_user_id", table_name="refresh_tokens")
    op.drop_table("refresh_tokens")


def downgrade() -> None:
    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"])
    op.create_table(
        "used_refresh_tokens",
        sa.Column("token_hash", sa.String(128), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_used_refresh_tokens_user_id", "used_refresh_tokens", ["user_id"])
