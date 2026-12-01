"""drop lk linkage and registration source lk

Revision ID: 003_drop_lk
Revises: 002_indexes
Create Date: 2026-11-27
"""

from alembic import op
import sqlalchemy as sa

revision = "003_drop_lk"
down_revision = "002_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("users", "lk_user_id")
    op.execute("DELETE FROM users WHERE registration_source = 'lk'")
    op.execute("ALTER TYPE registration_source RENAME TO registration_source_old")
    op.execute("CREATE TYPE registration_source AS ENUM ('bitrix')")
    op.execute(
        "ALTER TABLE users ALTER COLUMN registration_source TYPE registration_source "
        "USING registration_source::text::registration_source"
    )
    op.execute("DROP TYPE registration_source_old")


def downgrade() -> None:
    op.execute("CREATE TYPE registration_source_old AS ENUM ('bitrix', 'lk')")
    op.execute(
        "ALTER TABLE users ALTER COLUMN registration_source TYPE registration_source_old "
        "USING registration_source::text::registration_source_old"
    )
    op.execute("DROP TYPE registration_source")
    op.execute("ALTER TYPE registration_source_old RENAME TO registration_source")
    op.add_column("users", sa.Column("lk_user_id", sa.Integer(), nullable=True, unique=True))