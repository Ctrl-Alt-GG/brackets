"""Issue MatchZy configs for matches.

- Players can have the SteamID64 of their Steam account, unique among players. Existing players
  have none.
- `matchzy_settings` holds a tournament's MatchZy options and the random value its server
  credentials are derived from.
- `matchzy_runs` holds every config issued for a match, under an id of its own that MatchZy uses
  as its match id, and `matchzy_run_players` the players each one lists.

A downgrade needs MatchZy to have been unused: the previous schema can't hold SteamIDs, settings
or issued configs.

Revision ID: 39b93e7e4f24
Revises: e1322464790c
Create Date: 2026-11-30 00:00:01.000000
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "39b93e7e4f24"
down_revision: str = "e1322464790c"
branch_labels: str | None = None
depends_on: str | None = None

VETO_FIRST = sa.Enum("team1", "team2", "random", name="matchzy_veto_first")
SIDE_TYPE = sa.Enum("standard", "always_knife", "never_knife", "random", name="matchzy_side_type")
RUN_RETIREMENT = sa.Enum("REPLACED", "INVALIDATED", name="matchzy_run_retirement")


def upgrade() -> None:
    op.add_column("players", sa.Column("steam_id64", sa.BigInteger(), nullable=True))
    op.create_unique_constraint("uq_players_steam_id64", "players", ["steam_id64"])
    op.create_check_constraint(
        "ck_players_steam_id64",
        "players",
        "steam_id64 BETWEEN 76561197960265729 AND 76561202255233023",
    )

    op.create_table(
        "matchzy_settings",
        sa.Column("tournament_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "map_pool",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("players_per_team", sa.Integer(), server_default="5", nullable=False),
        sa.Column("wingman", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("veto_first", VETO_FIRST, server_default="team1", nullable=False),
        sa.Column("side_type", SIDE_TYPE, server_default="standard", nullable=False),
        sa.Column("key_generation", sa.LargeBinary(), nullable=True),
        sa.CheckConstraint(
            "players_per_team BETWEEN 1 AND 5", name="ck_matchzy_settings_players_per_team"
        ),
        sa.CheckConstraint(
            "NOT wingman OR players_per_team <= 2", name="ck_matchzy_settings_wingman_size"
        ),
        sa.CheckConstraint("cardinality(map_pool) <= 20", name="ck_matchzy_settings_map_pool_size"),
        sa.CheckConstraint(
            "key_generation IS NULL OR octet_length(key_generation) = 32",
            name="ck_matchzy_settings_key_generation",
        ),
        sa.ForeignKeyConstraint(
            ["tournament_id"],
            ["tournaments.id"],
            name="matchzy_settings_tournament_id_fkey",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("tournament_id", name="matchzy_settings_pkey"),
    )

    op.create_table(
        "matchzy_runs",
        sa.Column(
            "run_id",
            sa.Integer(),
            sa.Identity(start=1, minvalue=1, maxvalue=2147483647, cycle=False),
            nullable=False,
        ),
        sa.Column("tournament_id", sa.BigInteger(), nullable=False),
        sa.Column("match_id", sa.BigInteger(), nullable=True),
        sa.Column("best_of", sa.Integer(), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("retired", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retirement", RUN_RETIREMENT, nullable=True),
        sa.CheckConstraint("best_of BETWEEN 1 AND 9", name="ck_matchzy_runs_best_of"),
        sa.CheckConstraint(
            "(retired IS NULL) = (retirement IS NULL)", name="ck_matchzy_runs_retirement"
        ),
        sa.ForeignKeyConstraint(
            ["tournament_id"],
            ["tournaments.id"],
            name="matchzy_runs_tournament_id_fkey",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["match_id", "tournament_id"],
            ["matches.id", "matches.tournament_id"],
            name="matchzy_runs_match_id_fkey",
            ondelete="SET NULL (match_id)",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="matchzy_runs_created_by_fkey",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("run_id", name="matchzy_runs_pkey"),
        sa.UniqueConstraint("run_id", "tournament_id", name="uq_matchzy_runs_run_id_tournament_id"),
        sa.UniqueConstraint("run_id", "match_id", name="uq_matchzy_runs_run_id_match_id"),
    )
    op.create_index(
        "uq_matchzy_runs_current_match_id",
        "matchzy_runs",
        ["match_id"],
        unique=True,
        postgresql_where=sa.text("retired IS NULL"),
    )
    op.create_index("ix_matchzy_runs_tournament_id", "matchzy_runs", ["tournament_id"])
    op.create_index("ix_matchzy_runs_created_by", "matchzy_runs", ["created_by"])

    op.create_table(
        "matchzy_run_players",
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("steam_id64", sa.BigInteger(), nullable=False),
        sa.Column("slot", sa.SmallInteger(), nullable=False),
        sa.Column("player_id", sa.BigInteger(), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.CheckConstraint("slot IN (1, 2)", name="ck_matchzy_run_players_slot"),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["matchzy_runs.run_id"],
            name="matchzy_run_players_run_id_fkey",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["player_id"],
            ["players.id"],
            name="matchzy_run_players_player_id_fkey",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("run_id", "steam_id64", name="matchzy_run_players_pkey"),
    )
    op.create_index("ix_matchzy_run_players_player_id", "matchzy_run_players", ["player_id"])


def downgrade() -> None:
    _reject_rows("issued MatchZy configs", "SELECT run_id, match_id FROM matchzy_runs")
    _reject_rows("MatchZy settings", "SELECT tournament_id FROM matchzy_settings")
    _reject_rows("players' SteamIDs", "SELECT id, name FROM players WHERE steam_id64 IS NOT NULL")

    op.drop_index("ix_matchzy_run_players_player_id", table_name="matchzy_run_players")
    op.drop_table("matchzy_run_players")
    op.drop_index("ix_matchzy_runs_created_by", table_name="matchzy_runs")
    op.drop_index("ix_matchzy_runs_tournament_id", table_name="matchzy_runs")
    op.drop_index("uq_matchzy_runs_current_match_id", table_name="matchzy_runs")
    op.drop_table("matchzy_runs")
    op.drop_table("matchzy_settings")
    for enum in (RUN_RETIREMENT, SIDE_TYPE, VETO_FIRST):
        enum.drop(op.get_bind())

    op.drop_constraint("ck_players_steam_id64", "players", type_="check")
    op.drop_constraint("uq_players_steam_id64", "players", type_="unique")
    op.drop_column("players", "steam_id64")


def _reject_rows(description: str, query: str) -> None:
    rows = op.get_bind().exec_driver_sql(query).fetchmany(10)
    if rows:
        examples = "; ".join(str(tuple(row)) for row in rows)
        raise RuntimeError(
            f"Cannot downgrade: the previous schema can't hold {description}. Affected rows: "
            f"{examples}. Keep the current version while MatchZy data is needed. No records "
            "have been removed."
        )
