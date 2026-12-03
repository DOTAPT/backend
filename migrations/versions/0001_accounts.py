import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True),
        *[
            sa.Column(field, sa.String, nullable=False)
            for field in ("username", "email", "password_hash")
        ],
    )
    for field in ("username", "email"):
        op.create_index(
            f"uq_users_{field}", "users", [sa.text(f"lower({field})")], unique=True
        )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "favorite_heroes",
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("hero_id", sa.Integer, primary_key=True),
    )


def downgrade() -> None:
    for table in ("favorite_heroes", "sessions", "users"):
        op.drop_table(table)
