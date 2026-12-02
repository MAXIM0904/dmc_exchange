"""drop unused user password, email and registration source

Revision ID: 005_simplify_user
Revises: 004_bitrix_oauth
Create Date: 2026-12-02
"""

from alembic import op
import sqlalchemy as sa

revision = "005_simplify_user"
down_revision = "004_bitrix_oauth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("users", "password_hash")
    op.drop_column("users", "email")
    op.drop_column("users", "registration_source")
    op.execute("DROP TYPE registration_source")


def downgrade() -> None:
    op.execute("CREATE TYPE registration_source AS ENUM ('bitrix')")
    op.add_column(
        "users",
        sa.Column(
            "registration_source",
            sa.Enum("bitrix", name="registration_source", create_type=False),
            nullable=False,
            server_default="bitrix",
        ),
    )
    op.alter_column("users", "registration_source", server_default=None)
    op.add_column("users", sa.Column("email", sa.String(320), nullable=True))
    op.add_column("users", sa.Column("password_hash", sa.String(255), nullable=True))
