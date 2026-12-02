"""Play matches as series of games, scored per game or per match.

- A stage item says how many games its matches have (`best_of`) and whether organizers enter a
  match's score or each game's (`scoring_mode`). Existing stage items keep the scores they have:
  one game, scored per match.
- A match can have a series length of its own, and keeps the one it is played with once play has
  started (`frozen_best_of`). Matches that already have a result were played as one game.
- `match_games` holds the confirmed games, and `match_result_changes` the history of corrections.
- A match counts the changes to its result (`revision`), and a tournament those to what its public
  statistics show (`results_revision`).
- A match's planned duration covers every game of its series, so it can exceed a day.

A downgrade needs every stage item and match to be back at one game scored per match, and no
games or corrections to be stored: the previous schema can't hold them.

Revision ID: e1322464790c
Revises: f7c2a9e4b1d6
Create Date: 2026-11-30 00:00:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision: str = "e1322464790c"
down_revision: str = "f7c2a9e4b1d6"
branch_labels: str | None = None
depends_on: str | None = None

SCORING_MODE = sa.Enum("DIRECT", "PER_GAME", name="scoring_mode")
RESULT_CHANGE = sa.Enum(
    "GAME_SAVED",
    "GAME_RETRACTED",
    "GAME_VOIDED",
    "RESULT_RECORDED",
    "WALKOVER_AWARDED",
    "RESULT_RETRACTED",
    "RESULT_VOIDED",
    name="result_change",
)
PLAYED = "stage_item_input1_score <> 0 OR stage_item_input2_score <> 0 OR scoreless_result"


def upgrade() -> None:
    SCORING_MODE.create(op.get_bind())
    op.add_column(
        "stage_items", sa.Column("best_of", sa.Integer(), server_default="1", nullable=False)
    )
    op.add_column(
        "stage_items",
        sa.Column("scoring_mode", SCORING_MODE, server_default="DIRECT", nullable=False),
    )
    op.create_check_constraint("ck_stage_items_best_of", "stage_items", "best_of BETWEEN 1 AND 9")
    op.create_check_constraint(
        "ck_stage_items_knockout_best_of",
        "stage_items",
        "type <> 'SINGLE_ELIMINATION' OR best_of % 2 = 1",
    )

    op.add_column("matches", sa.Column("best_of", sa.Integer(), nullable=True))
    op.add_column("matches", sa.Column("frozen_best_of", sa.Integer(), nullable=True))
    op.add_column(
        "matches", sa.Column("revision", sa.Integer(), server_default="0", nullable=False)
    )
    op.create_check_constraint(
        "ck_matches_best_of", "matches", "best_of IS NULL OR best_of BETWEEN 1 AND 9"
    )
    op.create_check_constraint(
        "ck_matches_frozen_best_of",
        "matches",
        "frozen_best_of IS NULL OR frozen_best_of BETWEEN 1 AND 9",
    )
    op.create_check_constraint("ck_matches_revision", "matches", "revision >= 0")
    op.execute(f"UPDATE matches SET frozen_best_of = 1 WHERE {PLAYED}")
    op.drop_constraint("ck_matches_duration", "matches", type_="check")
    op.create_check_constraint(
        "ck_matches_duration", "matches", "duration_minutes BETWEEN 1 AND 12960"
    )

    op.add_column(
        "tournaments",
        sa.Column("results_revision", sa.BigInteger(), server_default="0", nullable=False),
    )

    op.create_table(
        "match_games",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("tournament_id", sa.BigInteger(), nullable=False),
        sa.Column("match_id", sa.BigInteger(), nullable=False),
        sa.Column("game_number", sa.Integer(), nullable=False),
        sa.Column("score1", sa.Integer(), nullable=False),
        sa.Column("score2", sa.Integer(), nullable=False),
        sa.Column("map_name", sa.Text(), nullable=True),
        sa.Column(
            "created", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("game_number BETWEEN 1 AND 9", name="ck_match_games_game_number"),
        sa.CheckConstraint(
            "map_name IS NULL OR char_length(map_name) BETWEEN 1 AND 64",
            name="ck_match_games_map_name",
        ),
        sa.CheckConstraint(
            "score1 BETWEEN 0 AND 1000 AND score2 BETWEEN 0 AND 1000", name="ck_match_games_scores"
        ),
        sa.ForeignKeyConstraint(
            ["match_id", "tournament_id"],
            ["matches.id", "matches.tournament_id"],
            name="match_games_match_id_fkey",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="match_games_pkey"),
        sa.UniqueConstraint("match_id", "game_number", name="uq_match_games_match_id_game_number"),
    )

    op.create_table(
        "match_result_changes",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("tournament_id", sa.BigInteger(), nullable=False),
        sa.Column("match_id", sa.BigInteger(), nullable=False),
        sa.Column("game_number", sa.Integer(), nullable=True),
        sa.Column("change", RESULT_CHANGE, nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "created", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("before_score1", sa.Integer(), nullable=True),
        sa.Column("before_score2", sa.Integer(), nullable=True),
        sa.Column("before_map_name", sa.Text(), nullable=True),
        sa.Column("after_score1", sa.Integer(), nullable=True),
        sa.Column("after_score2", sa.Integer(), nullable=True),
        sa.Column("after_map_name", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "reason IS NULL OR char_length(reason) BETWEEN 1 AND 500",
            name="ck_match_result_changes_reason",
        ),
        sa.ForeignKeyConstraint(
            ["tournament_id"],
            ["tournaments.id"],
            name="match_result_changes_tournament_id_fkey",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="match_result_changes_user_id_fkey",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="match_result_changes_pkey"),
    )
    op.create_index(
        "ix_match_result_changes_tournament_id_match_id",
        "match_result_changes",
        ["tournament_id", "match_id"],
    )
    op.create_index("ix_match_result_changes_user_id", "match_result_changes", ["user_id"])


def downgrade() -> None:
    _reject_rows("confirmed games", "SELECT match_id, game_number FROM match_games")
    _reject_rows("result corrections", "SELECT match_id, change::text FROM match_result_changes")
    _reject_rows(
        "stage items with series or per-game scoring",
        "SELECT id, name FROM stage_items WHERE best_of <> 1 OR scoring_mode <> 'DIRECT'",
    )
    _reject_rows(
        "matches with a series length of their own, or longer than a day",
        "SELECT id, best_of, frozen_best_of, duration_minutes FROM matches "
        "WHERE best_of IS NOT NULL OR frozen_best_of <> 1 OR duration_minutes > 1440",
    )

    op.drop_index("ix_match_result_changes_user_id", table_name="match_result_changes")
    op.drop_index(
        "ix_match_result_changes_tournament_id_match_id", table_name="match_result_changes"
    )
    op.drop_table("match_result_changes")
    RESULT_CHANGE.drop(op.get_bind())
    op.drop_table("match_games")
    op.drop_column("tournaments", "results_revision")

    op.drop_constraint("ck_matches_duration", "matches", type_="check")
    op.create_check_constraint(
        "ck_matches_duration", "matches", "duration_minutes BETWEEN 1 AND 1440"
    )
    for name in ("ck_matches_revision", "ck_matches_frozen_best_of", "ck_matches_best_of"):
        op.drop_constraint(name, "matches", type_="check")
    for column in ("revision", "frozen_best_of", "best_of"):
        op.drop_column("matches", column)

    for name in ("ck_stage_items_knockout_best_of", "ck_stage_items_best_of"):
        op.drop_constraint(name, "stage_items", type_="check")
    op.drop_column("stage_items", "scoring_mode")
    op.drop_column("stage_items", "best_of")
    SCORING_MODE.drop(op.get_bind())


def _reject_rows(description: str, query: str) -> None:
    rows = op.get_bind().exec_driver_sql(query).fetchmany(10)
    if rows:
        examples = "; ".join(str(tuple(row)) for row in rows)
        raise RuntimeError(
            f"Cannot downgrade: the previous schema can't hold {description}. Affected rows: "
            f"{examples}. Run the tournaments affected with one game per match, scored per "
            "match, in the current version first. No records have been removed."
        )
