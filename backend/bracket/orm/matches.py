from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, query_expression, relationship

from bracket.models.enums import ResultChange
from bracket.orm.base import Base

if TYPE_CHECKING:
    from bracket.orm.stages import StageItemInput


class Round(Base):
    __tablename__ = "rounds"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tournament_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    is_draft: Mapped[bool] = mapped_column(Boolean, nullable=False)
    stage_item_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    matches: Mapped[list[Match]] = relationship(order_by="Match.id", lazy="raise", viewonly=True)

    __table_args__ = (
        UniqueConstraint("id", "tournament_id", name="uq_rounds_id_tournament_id"),
        ForeignKeyConstraint(
            ["stage_item_id", "tournament_id"],
            ["stage_items.id", "stage_items.tournament_id"],
            name="rounds_stage_item_id_fkey",
            ondelete="CASCADE",
        ),
        Index("ix_rounds_stage_item_id", "stage_item_id"),
    )


class Match(Base):
    __tablename__ = "matches"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tournament_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    margin_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    custom_duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    custom_margin_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    round_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    stage_item_input1_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    stage_item_input2_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    stage_item_input1_winner_from_match_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    stage_item_input2_winner_from_match_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    stage_item_input1_score: Mapped[int] = mapped_column(Integer, nullable=False)
    stage_item_input2_score: Mapped[int] = mapped_column(Integer, nullable=False)
    scoreless_result: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # The organizers' series length for this match, instead of its stage item's.
    best_of: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The series length the match is played with, kept once play is committed: a config was
    # issued, a game confirmed or a result recorded. Later changes of the stage item's length
    # don't reach it then.
    frozen_best_of: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Counts the changes to the match's official result, so that edits made from the same state
    # can't overwrite each other unseen.
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    games: Mapped[list[MatchGame]] = relationship(
        order_by="MatchGame.game_number", lazy="raise", viewonly=True
    )
    stage_item_input1: Mapped[StageItemInput | None] = relationship(
        foreign_keys=[stage_item_input1_id, tournament_id], lazy="raise", viewonly=True
    )
    stage_item_input2: Mapped[StageItemInput | None] = relationship(
        foreign_keys=[stage_item_input2_id, tournament_id], lazy="raise", viewonly=True
    )

    __table_args__ = (
        UniqueConstraint("id", "tournament_id", name="uq_matches_id_tournament_id"),
        ForeignKeyConstraint(
            ["round_id", "tournament_id"],
            ["rounds.id", "rounds.tournament_id"],
            name="matches_round_id_fkey",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["stage_item_input1_id", "tournament_id"],
            ["stage_item_inputs.id", "stage_item_inputs.tournament_id"],
            name="matches_stage_item_input1_id_fkey",
        ),
        ForeignKeyConstraint(
            ["stage_item_input2_id", "tournament_id"],
            ["stage_item_inputs.id", "stage_item_inputs.tournament_id"],
            name="matches_stage_item_input2_id_fkey",
        ),
        ForeignKeyConstraint(
            ["stage_item_input1_winner_from_match_id", "tournament_id"],
            ["matches.id", "matches.tournament_id"],
            name="matches_stage_item_input1_winner_from_match_id_fkey",
            ondelete="SET NULL (stage_item_input1_winner_from_match_id)",
        ),
        ForeignKeyConstraint(
            ["stage_item_input2_winner_from_match_id", "tournament_id"],
            ["matches.id", "matches.tournament_id"],
            name="matches_stage_item_input2_winner_from_match_id_fkey",
            ondelete="SET NULL (stage_item_input2_winner_from_match_id)",
        ),
        CheckConstraint(
            "stage_item_input1_score BETWEEN 0 AND 100000 "
            "AND stage_item_input2_score BETWEEN 0 AND 100000",
            name="ck_matches_scores",
        ),
        CheckConstraint(
            "NOT scoreless_result OR (stage_item_input1_score = 0 AND stage_item_input2_score = 0)",
            name="ck_matches_scoreless_result",
        ),
        CheckConstraint(
            "stage_item_input1_id IS NULL OR stage_item_input2_id IS NULL "
            "OR stage_item_input1_id <> stage_item_input2_id",
            name="ck_matches_distinct_inputs",
        ),
        # A series takes as long as its games: up to nine of at most a day each.
        CheckConstraint("duration_minutes BETWEEN 1 AND 12960", name="ck_matches_duration"),
        CheckConstraint("margin_minutes BETWEEN 0 AND 1440", name="ck_matches_margin"),
        CheckConstraint(
            "custom_duration_minutes IS NULL OR custom_duration_minutes BETWEEN 1 AND 1440",
            name="ck_matches_custom_duration",
        ),
        CheckConstraint(
            "custom_margin_minutes IS NULL OR custom_margin_minutes BETWEEN 0 AND 1440",
            name="ck_matches_custom_margin",
        ),
        CheckConstraint("best_of IS NULL OR best_of BETWEEN 1 AND 9", name="ck_matches_best_of"),
        CheckConstraint(
            "frozen_best_of IS NULL OR frozen_best_of BETWEEN 1 AND 9",
            name="ck_matches_frozen_best_of",
        ),
        CheckConstraint("revision >= 0", name="ck_matches_revision"),
        Index("ix_matches_round_id", "round_id"),
    )


class MatchGame(Base):
    """
    A confirmed game of a match played as a series: its final score against the two teams of the
    match, in the order of the match's slots. Games are numbered from 1 in the order played.
    """

    __tablename__ = "match_games"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tournament_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    match_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    game_number: Mapped[int] = mapped_column(Integer, nullable=False)
    score1: Mapped[int] = mapped_column(Integer, nullable=False)
    score2: Mapped[int] = mapped_column(Integer, nullable=False)
    map_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Whether the game has players' statistics: see `bracket.sql.stages`.
    has_stats: Mapped[bool] = query_expression(false())

    __table_args__ = (
        UniqueConstraint("match_id", "game_number", name="uq_match_games_match_id_game_number"),
        ForeignKeyConstraint(
            ["match_id", "tournament_id"],
            ["matches.id", "matches.tournament_id"],
            name="match_games_match_id_fkey",
            ondelete="CASCADE",
        ),
        CheckConstraint("game_number BETWEEN 1 AND 9", name="ck_match_games_game_number"),
        CheckConstraint(
            "score1 BETWEEN 0 AND 1000 AND score2 BETWEEN 0 AND 1000", name="ck_match_games_scores"
        ),
        CheckConstraint(
            "map_name IS NULL OR char_length(map_name) BETWEEN 1 AND 64",
            name="ck_match_games_map_name",
        ),
    )


class MatchResultChange(Base):
    """
    A change to a match's official result: a game or the match's own score, before and after.
    The history stays with the tournament when the match itself is deleted.
    """

    __tablename__ = "match_result_changes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tournament_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False
    )
    match_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # `None` for a change to the match's own score.
    game_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    change: Mapped[ResultChange] = mapped_column(
        Enum(ResultChange, name="result_change", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    before_score1: Mapped[int | None] = mapped_column(Integer, nullable=True)
    before_score2: Mapped[int | None] = mapped_column(Integer, nullable=True)
    before_map_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    after_score1: Mapped[int | None] = mapped_column(Integer, nullable=True)
    after_score2: Mapped[int | None] = mapped_column(Integer, nullable=True)
    after_map_name: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_match_result_changes_tournament_id_match_id", "tournament_id", "match_id"),
        Index("ix_match_result_changes_user_id", "user_id"),
        CheckConstraint(
            "reason IS NULL OR char_length(reason) BETWEEN 1 AND 500",
            name="ck_match_result_changes_reason",
        ),
    )
