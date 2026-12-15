"""Restrict deleting players in tournament lineups and drop dead user schema.

- `tournament_players.player_id` changes from `ON DELETE CASCADE` to `ON DELETE RESTRICT` so
  deleting a player cannot erase them from open or archived tournament lineups.
- `users.account_type` and its `account_type` enum were dead single-value SaaS remnants.
- `ix_users_email` is redundant with the case-insensitive unique `ix_users_email_lower` index.

Revision ID: a8d3f2c1e9b0
Revises: 57cf394a2e56
Create Date: 2026-12-15 11:00:00.000000
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ENUM

from alembic import op

revision: str = "a8d3f2c1e9b0"
down_revision: str = "57cf394a2e56"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.drop_constraint(
        "tournament_players_player_id_fkey", "tournament_players", type_="foreignkey"
    )
    op.create_foreign_key(
        "tournament_players_player_id_fkey",
        "tournament_players",
        "players",
        ["player_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.drop_index("ix_users_email", table_name="users")
    op.drop_column("users", "account_type")
    ENUM("REGULAR", name="account_type").drop(op.get_bind(), checkfirst=False)


def downgrade() -> None:
    account_type = ENUM("REGULAR", name="account_type", create_type=False)
    account_type.create(op.get_bind(), checkfirst=False)
    op.add_column(
        "users",
        sa.Column("account_type", account_type, server_default="REGULAR", nullable=False),
    )
    op.alter_column("users", "account_type", server_default=None)
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.drop_constraint(
        "tournament_players_player_id_fkey", "tournament_players", type_="foreignkey"
    )
    op.create_foreign_key(
        "tournament_players_player_id_fkey",
        "tournament_players",
        "players",
        ["player_id"],
        ["id"],
        ondelete="CASCADE",
    )
