"""Existing accounts receive the migration time as their initial timestamps."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    for field in ("created_at", "updated_at"):
        op.add_column(
            "users",
            sa.Column(
                field,
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )


def downgrade() -> None:
    op.drop_column("users", "updated_at")
    op.drop_column("users", "created_at")
