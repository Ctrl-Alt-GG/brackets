"""Keep the statistics MatchZy writes for the games of matches, and publish confirmed ones.

- `matchzy_game_stats` holds the statistics file of a game of a match, from when it arrives: the
  config it was written for, and its digest. Visitors see it once the game's score is confirmed.
- `matchzy_player_stats` holds each player's row of such a file: their counters, and whom they were
  attributed to.

A downgrade needs no statistics to have been received: the previous schema can't hold them.

Revision ID: 57cf394a2e56
Revises: 39b93e7e4f24
Create Date: 2026-11-30 00:00:02.000000
"""

import sqlalchemy as sa

from alembic import op

revision: str = "57cf394a2e56"
down_revision: str = "39b93e7e4f24"
branch_labels: str | None = None
depends_on: str | None = None

# The counters of a player's statistics in a MatchZy export, as of this revision.
STAT_COUNTERS = (
    "kills",
    "deaths",
    "damage",
    "assists",
    "enemy5ks",
    "enemy4ks",
    "enemy3ks",
    "enemy2ks",
    "utility_count",
    "utility_damage",
    "utility_successes",
    "utility_enemies",
    "flash_count",
    "flash_successes",
    "health_points_removed_total",
    "health_points_dealt_total",
    "shots_fired_total",
    "shots_on_target_total",
    "v1_count",
    "v1_wins",
    "v2_count",
    "v2_wins",
    "entry_count",
    "entry_wins",
    "equipment_value",
    "money_saved",
    "kill_reward",
    "live_time",
    "head_shot_kills",
    "cash_earned",
    "enemies_flashed",
)


def upgrade() -> None:
    op.create_table(
        "matchzy_game_stats",
        sa.Column("match_id", sa.BigInteger(), nullable=False),
        sa.Column("game_number", sa.Integer(), nullable=False),
        sa.Column("tournament_id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("digest", sa.Text(), nullable=False),
        sa.CheckConstraint("digest ~ '^[0-9a-f]{64}$'", name="ck_matchzy_game_stats_digest"),
        sa.CheckConstraint("game_number BETWEEN 1 AND 9", name="ck_matchzy_game_stats_game_number"),
        sa.ForeignKeyConstraint(
            ["match_id", "tournament_id"],
            ["matches.id", "matches.tournament_id"],
            name="matchzy_game_stats_match_id_fkey",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id", "match_id"],
            ["matchzy_runs.run_id", "matchzy_runs.match_id"],
            name="matchzy_game_stats_run_id_fkey",
        ),
        sa.PrimaryKeyConstraint("match_id", "game_number", name="matchzy_game_stats_pkey"),
    )
    op.create_index("ix_matchzy_game_stats_tournament_id", "matchzy_game_stats", ["tournament_id"])
    op.create_index("ix_matchzy_game_stats_run_id", "matchzy_game_stats", ["run_id", "match_id"])

    op.create_table(
        "matchzy_player_stats",
        sa.Column("match_id", sa.BigInteger(), nullable=False),
        sa.Column("game_number", sa.Integer(), nullable=False),
        sa.Column("steam_id64", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("team", sa.Text(), nullable=False),
        sa.Column("slot", sa.SmallInteger(), nullable=True),
        sa.Column("player_id", sa.BigInteger(), nullable=True),
        *(sa.Column(counter, sa.Integer(), nullable=False) for counter in STAT_COUNTERS),
        sa.CheckConstraint(
            " AND ".join(f"{counter} >= 0" for counter in STAT_COUNTERS),
            name="ck_matchzy_player_stats_counters",
        ),
        sa.CheckConstraint("slot IS NULL OR slot IN (1, 2)", name="ck_matchzy_player_stats_slot"),
        sa.ForeignKeyConstraint(
            ["match_id", "game_number"],
            ["matchzy_game_stats.match_id", "matchzy_game_stats.game_number"],
            name="matchzy_player_stats_game_fkey",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["player_id"],
            ["players.id"],
            name="matchzy_player_stats_player_id_fkey",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint(
            "match_id", "game_number", "steam_id64", name="matchzy_player_stats_pkey"
        ),
    )
    op.create_index("ix_matchzy_player_stats_player_id", "matchzy_player_stats", ["player_id"])


def downgrade() -> None:
    rows = (
        op.get_bind()
        .exec_driver_sql("SELECT match_id, game_number FROM matchzy_game_stats")
        .fetchmany(10)
    )
    if rows:
        examples = "; ".join(str(tuple(row)) for row in rows)
        raise RuntimeError(
            "Cannot downgrade: the previous schema can't hold MatchZy statistics. "
            f"Affected games (match, game): {examples}. Keep the current version while they are "
            "needed. No records have been removed."
        )

    op.drop_index("ix_matchzy_player_stats_player_id", table_name="matchzy_player_stats")
    op.drop_table("matchzy_player_stats")
    op.drop_index("ix_matchzy_game_stats_run_id", table_name="matchzy_game_stats")
    op.drop_index("ix_matchzy_game_stats_tournament_id", table_name="matchzy_game_stats")
    op.drop_table("matchzy_game_stats")
