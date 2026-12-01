"""indexes for activity list and published news

Revision ID: 002_indexes
Revises: 001_initial
Create Date: 2026-11-27
"""

from alembic import op

revision = "002_indexes"
down_revision = "001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_activity_log_created_at", "activity_log", ["created_at"])
    op.create_index("ix_activity_log_user_id", "activity_log", ["user_id"])
    op.create_index("ix_news_published_created", "news", ["is_published", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_news_published_created", table_name="news")
    op.drop_index("ix_activity_log_user_id", table_name="activity_log")
    op.drop_index("ix_activity_log_created_at", table_name="activity_log")
