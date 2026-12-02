"""
MatchZy, the Counter-Strike 2 match plugin: a tournament's settings for it, the configs issued to
game servers for matches, and the statistics files that servers and organizers send back.

A config is issued once per run of a match under an id of its own (`run_id`), which MatchZy uses as
its match id. Statistics files name that id, so a file finds the match and the config it is of.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from bracket.models.enums import MATCHZY_STAT_COUNTERS, RunRetirement, SideType, VetoFirst
from bracket.orm.base import Base


def _values(enum: type[Any]) -> list[str]:
    return [member.value for member in enum]


class MatchZySettings(Base):
    """
    How a tournament's matches are set up on MatchZy servers. The credentials of its servers are
    derived from `key_generation`, a random value that every enabling and every rotation replaces.
    """

    __tablename__ = "matchzy_settings"

    tournament_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("tournaments.id", ondelete="CASCADE"), primary_key=True
    )
    # The maps to play or veto from, in order.
    map_pool: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    players_per_team: Mapped[int] = mapped_column(Integer, nullable=False, server_default="5")
    wingman: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    veto_first: Mapped[VetoFirst] = mapped_column(
        Enum(VetoFirst, name="matchzy_veto_first", values_callable=_values),
        nullable=False,
        server_default=VetoFirst.TEAM1.value,
    )
    side_type: Mapped[SideType] = mapped_column(
        Enum(SideType, name="matchzy_side_type", values_callable=_values),
        nullable=False,
        server_default=SideType.STANDARD.value,
    )
    # `None` while MatchZy is disabled, which revokes every credential.
    key_generation: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "players_per_team BETWEEN 1 AND 5", name="ck_matchzy_settings_players_per_team"
        ),
        CheckConstraint(
            "NOT wingman OR players_per_team <= 2", name="ck_matchzy_settings_wingman_size"
        ),
        CheckConstraint("cardinality(map_pool) <= 20", name="ck_matchzy_settings_map_pool_size"),
        CheckConstraint(
            "key_generation IS NULL OR octet_length(key_generation) = 32",
            name="ck_matchzy_settings_key_generation",
        ),
    )


class MatchZyRun(Base):
    """
    A config issued for a match, which a game server loads. It never changes: a changed lineup or
    setting is a new run with a new id. A match has one current run at most; the others are
    retired, with the statistics of their games, and statistics files for them are refused.
    """

    __tablename__ = "matchzy_runs"

    # MatchZy's match id: positive, and within 32 bits, as MatchZy's tables store it.
    run_id: Mapped[int] = mapped_column(
        Integer,
        Identity(start=1, minvalue=1, maxvalue=2_147_483_647, cycle=False),
        primary_key=True,
    )
    tournament_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("tournaments.id", ondelete="CASCADE"), nullable=False
    )
    # `None` once the match is deleted. The run stays, so that its files are recognized.
    match_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    best_of: Mapped[int] = mapped_column(Integer, nullable=False)
    # The config exactly as issued, which a server loads and the organizers download.
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    retired: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retirement: Mapped[RunRetirement | None] = mapped_column(
        Enum(RunRetirement, name="matchzy_run_retirement", values_callable=_values),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint("run_id", "tournament_id", name="uq_matchzy_runs_run_id_tournament_id"),
        UniqueConstraint("run_id", "match_id", name="uq_matchzy_runs_run_id_match_id"),
        ForeignKeyConstraint(
            ["match_id", "tournament_id"],
            ["matches.id", "matches.tournament_id"],
            name="matchzy_runs_match_id_fkey",
            ondelete="SET NULL (match_id)",
        ),
        CheckConstraint("best_of BETWEEN 1 AND 9", name="ck_matchzy_runs_best_of"),
        CheckConstraint(
            "(retired IS NULL) = (retirement IS NULL)", name="ck_matchzy_runs_retirement"
        ),
        Index(
            "uq_matchzy_runs_current_match_id",
            "match_id",
            unique=True,
            postgresql_where=retired.is_(None),
        ),
        Index("ix_matchzy_runs_tournament_id", "tournament_id"),
        Index("ix_matchzy_runs_created_by", "created_by"),
    )


class MatchZyRunPlayer(Base):
    """
    A player a run's config lists, as issued: the team slot and name they were issued with. Their
    statistics are attributed by this, not by today's rosters.
    """

    __tablename__ = "matchzy_run_players"

    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("matchzy_runs.run_id", ondelete="CASCADE"), primary_key=True
    )
    steam_id64: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    slot: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # `None` once the player is deleted from the shared player directory.
    player_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("players.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("slot IN (1, 2)", name="ck_matchzy_run_players_slot"),
        Index("ix_matchzy_run_players_player_id", "player_id"),
    )


class MatchZyGameStats(Base):
    """
    The statistics file of a game of a match, kept from when it arrives: a game has one at most.
    Visitors see it once the game's score is confirmed. It is of the match's current config, whose
    players its rows are attributed by, and goes with that config or with its game.
    """

    __tablename__ = "matchzy_game_stats"

    match_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    game_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    tournament_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    run_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # SHA-256 of the file, in hexadecimal, which tells the same file sent again from another one.
    digest: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["match_id", "tournament_id"],
            ["matches.id", "matches.tournament_id"],
            name="matchzy_game_stats_match_id_fkey",
            ondelete="CASCADE",
        ),
        # The file was written for a config of the same match.
        ForeignKeyConstraint(
            ["run_id", "match_id"],
            ["matchzy_runs.run_id", "matchzy_runs.match_id"],
            name="matchzy_game_stats_run_id_fkey",
        ),
        CheckConstraint("game_number BETWEEN 1 AND 9", name="ck_matchzy_game_stats_game_number"),
        CheckConstraint("digest ~ '^[0-9a-f]{64}$'", name="ck_matchzy_game_stats_digest"),
        Index("ix_matchzy_game_stats_tournament_id", "tournament_id"),
        Index("ix_matchzy_game_stats_run_id", "run_id", "match_id"),
    )


class MatchZyPlayerStats(Base):
    """
    A player's row of a game's statistics file. `slot` and `player_id` say whom it was attributed
    to when it arrived, by the config's players: `None` when it couldn't be.
    """

    __tablename__ = "matchzy_player_stats"

    match_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    game_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    steam_id64: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    # The name and team the server wrote, as they were.
    name: Mapped[str] = mapped_column(Text, nullable=False)
    team: Mapped[str] = mapped_column(Text, nullable=False)
    slot: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    player_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("players.id", ondelete="SET NULL"), nullable=True
    )
    kills: Mapped[int] = mapped_column(Integer, nullable=False)
    deaths: Mapped[int] = mapped_column(Integer, nullable=False)
    damage: Mapped[int] = mapped_column(Integer, nullable=False)
    assists: Mapped[int] = mapped_column(Integer, nullable=False)
    enemy5ks: Mapped[int] = mapped_column(Integer, nullable=False)
    enemy4ks: Mapped[int] = mapped_column(Integer, nullable=False)
    enemy3ks: Mapped[int] = mapped_column(Integer, nullable=False)
    enemy2ks: Mapped[int] = mapped_column(Integer, nullable=False)
    utility_count: Mapped[int] = mapped_column(Integer, nullable=False)
    utility_damage: Mapped[int] = mapped_column(Integer, nullable=False)
    utility_successes: Mapped[int] = mapped_column(Integer, nullable=False)
    utility_enemies: Mapped[int] = mapped_column(Integer, nullable=False)
    flash_count: Mapped[int] = mapped_column(Integer, nullable=False)
    flash_successes: Mapped[int] = mapped_column(Integer, nullable=False)
    health_points_removed_total: Mapped[int] = mapped_column(Integer, nullable=False)
    health_points_dealt_total: Mapped[int] = mapped_column(Integer, nullable=False)
    shots_fired_total: Mapped[int] = mapped_column(Integer, nullable=False)
    shots_on_target_total: Mapped[int] = mapped_column(Integer, nullable=False)
    v1_count: Mapped[int] = mapped_column(Integer, nullable=False)
    v1_wins: Mapped[int] = mapped_column(Integer, nullable=False)
    v2_count: Mapped[int] = mapped_column(Integer, nullable=False)
    v2_wins: Mapped[int] = mapped_column(Integer, nullable=False)
    entry_count: Mapped[int] = mapped_column(Integer, nullable=False)
    entry_wins: Mapped[int] = mapped_column(Integer, nullable=False)
    equipment_value: Mapped[int] = mapped_column(Integer, nullable=False)
    money_saved: Mapped[int] = mapped_column(Integer, nullable=False)
    kill_reward: Mapped[int] = mapped_column(Integer, nullable=False)
    live_time: Mapped[int] = mapped_column(Integer, nullable=False)
    head_shot_kills: Mapped[int] = mapped_column(Integer, nullable=False)
    cash_earned: Mapped[int] = mapped_column(Integer, nullable=False)
    enemies_flashed: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["match_id", "game_number"],
            ["matchzy_game_stats.match_id", "matchzy_game_stats.game_number"],
            name="matchzy_player_stats_game_fkey",
            ondelete="CASCADE",
        ),
        CheckConstraint("slot IS NULL OR slot IN (1, 2)", name="ck_matchzy_player_stats_slot"),
        CheckConstraint(
            " AND ".join(f"{counter} >= 0" for counter in MATCHZY_STAT_COUNTERS),
            name="ck_matchzy_player_stats_counters",
        ),
        Index("ix_matchzy_player_stats_player_id", "player_id"),
    )
