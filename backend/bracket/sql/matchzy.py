"""MatchZy settings, issued configs and games' statistics, as stored."""

from collections import defaultdict
from collections.abc import Collection
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import Select, and_, delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from bracket import orm
from bracket.models.enums import (
    MATCHZY_STAT_COUNTERS,
    RunRetirement,
    SideType,
    TournamentStatus,
    VetoFirst,
)
from bracket.sql.matches import has_result
from bracket.utils.id_types import MatchId, PlayerId, TeamId, TournamentId, UserId
from bracket.utils.types import ensure_utc


@dataclass(frozen=True, slots=True)
class MatchEvidence:
    """Game-server artifacts recorded for a match: its active MatchZy run and map stats files."""

    run_id: int | None = None
    # The games that have statistics, whether their scores are confirmed or not.
    stats_games: frozenset[int] = field(default_factory=frozenset)


class TournamentEvidence(dict[MatchId, MatchEvidence]):
    """The evidence of a tournament's matches, by match. A match that has none reads as empty."""

    def __missing__(self, match_id: MatchId) -> MatchEvidence:
        return MatchEvidence()


async def get_match_evidence(
    session: AsyncSession, tournament_id: TournamentId
) -> TournamentEvidence:
    """
    The tournament's matches with a current config, and the games they have statistics for. Only
    those have statistics: they are of the current config, and go with it.
    """
    rows = await session.execute(
        select(orm.MatchZyRun.match_id, orm.MatchZyRun.run_id, orm.MatchZyGameStats.game_number)
        .outerjoin(orm.MatchZyGameStats, orm.MatchZyGameStats.run_id == orm.MatchZyRun.run_id)
        .where(
            orm.MatchZyRun.tournament_id == tournament_id,
            orm.MatchZyRun.retired.is_(None),
            orm.MatchZyRun.match_id.is_not(None),
        )
    )
    runs: dict[MatchId, int] = {}
    stats: defaultdict[MatchId, set[int]] = defaultdict(set)
    for match_id, run_id, game_number in rows:
        # The query only selects runs of matches.
        assert match_id is not None
        runs[MatchId(match_id)] = run_id
        if game_number is not None:
            stats[MatchId(match_id)].add(game_number)
    return TournamentEvidence(
        {
            match_id: MatchEvidence(run_id=run_id, stats_games=frozenset(stats[match_id]))
            for match_id, run_id in runs.items()
        }
    )


async def retire_current_runs(
    session: AsyncSession, match_ids: Collection[MatchId], retirement: RunRetirement
) -> set[MatchId]:
    """
    Retire the current configs of these matches, with the statistics of their games. Returns the
    matches that had one.
    """
    if not match_ids:
        return set()
    rows = await session.execute(
        update(orm.MatchZyRun)
        .where(orm.MatchZyRun.match_id.in_(match_ids), orm.MatchZyRun.retired.is_(None))
        .values(retired=func.now(), retirement=retirement)
        .returning(orm.MatchZyRun.run_id, orm.MatchZyRun.match_id)
        .execution_options(synchronize_session=False)
    )
    # Only runs of these matches are retired.
    retired = {run_id: MatchId(match_id) for run_id, match_id in rows if match_id is not None}
    if retired:
        await session.execute(
            delete(orm.MatchZyGameStats)
            .where(orm.MatchZyGameStats.run_id.in_(retired))
            .execution_options(synchronize_session=False)
        )
    return set(retired.values())


async def drop_game_stats(
    session: AsyncSession, match_id: MatchId, game_numbers: Collection[int]
) -> None:
    """Drop the statistics of these games of the match, with their players' rows."""
    if not game_numbers:
        return
    await session.execute(
        delete(orm.MatchZyGameStats)
        .where(
            orm.MatchZyGameStats.match_id == match_id,
            orm.MatchZyGameStats.game_number.in_(game_numbers),
        )
        .execution_options(synchronize_session=False)
    )


@dataclass(frozen=True, slots=True)
class StoredSettings:
    """A tournament's MatchZy settings. The defaults are those of a tournament that saved none."""

    tournament_id: TournamentId
    map_pool: list[str] = field(default_factory=list)
    players_per_team: int = 5
    wingman: bool = False
    veto_first: VetoFirst = VetoFirst.TEAM1
    side_type: SideType = SideType.STANDARD
    # `None` while MatchZy is disabled.
    key_generation: bytes | None = None

    @property
    def enabled(self) -> bool:
        return self.key_generation is not None


async def get_settings(session: AsyncSession, tournament_id: TournamentId) -> StoredSettings:
    entity = await session.get(orm.MatchZySettings, tournament_id, populate_existing=True)
    if entity is None:
        return StoredSettings(tournament_id=tournament_id)
    return StoredSettings(
        tournament_id=TournamentId(entity.tournament_id),
        map_pool=list(entity.map_pool),
        players_per_team=entity.players_per_team,
        wingman=entity.wingman,
        veto_first=entity.veto_first,
        side_type=entity.side_type,
        key_generation=entity.key_generation,
    )


async def sql_save_settings(session: AsyncSession, settings: StoredSettings) -> None:
    values = asdict(settings)
    await session.execute(
        pg_insert(orm.MatchZySettings)
        .values(values)
        .on_conflict_do_update(index_elements=["tournament_id"], set_=values)
    )


@dataclass(frozen=True, slots=True)
class IssuedPlayer:
    steam_id64: int
    slot: int
    player_id: PlayerId | None
    name: str


@dataclass(frozen=True, slots=True)
class StoredRun:
    run_id: int
    tournament_id: TournamentId
    match_id: MatchId | None
    best_of: int
    config: dict[str, Any]
    created: datetime
    retired: datetime | None
    retirement: RunRetirement | None

    @property
    def is_current(self) -> bool:
        return self.retired is None and self.match_id is not None


def _stored_run(entity: orm.MatchZyRun) -> StoredRun:
    return StoredRun(
        run_id=entity.run_id,
        tournament_id=TournamentId(entity.tournament_id),
        match_id=MatchId(entity.match_id) if entity.match_id is not None else None,
        best_of=entity.best_of,
        config=entity.config,
        created=ensure_utc(entity.created),
        retired=ensure_utc(entity.retired) if entity.retired else None,
        retirement=entity.retirement,
    )


async def get_run(
    session: AsyncSession, tournament_id: TournamentId, run_id: int
) -> StoredRun | None:
    """The run, if it is one of the tournament's."""
    entity = await session.scalar(
        select(orm.MatchZyRun)
        .where(orm.MatchZyRun.run_id == run_id, orm.MatchZyRun.tournament_id == tournament_id)
        .execution_options(populate_existing=True)
    )
    return _stored_run(entity) if entity is not None else None


async def get_loadable_config(
    session: AsyncSession, tournament_id: TournamentId, run_id: int
) -> dict[str, Any] | None:
    """Only a current run for an open event with no result or confirmed game may restart."""
    config = await session.scalar(
        select(orm.MatchZyRun.config)
        .join(orm.Tournament, orm.Tournament.id == orm.MatchZyRun.tournament_id)
        .join(orm.Match, orm.Match.id == orm.MatchZyRun.match_id)
        .where(
            orm.MatchZyRun.run_id == run_id,
            orm.MatchZyRun.tournament_id == tournament_id,
            orm.MatchZyRun.retired.is_(None),
            orm.Tournament.status == TournamentStatus.OPEN,
            orm.Match.tournament_id == tournament_id,
            ~has_result(),
            ~exists().where(orm.MatchGame.match_id == orm.Match.id),
        )
    )
    return dict(config) if config is not None else None


async def get_current_run(session: AsyncSession, match_id: MatchId) -> StoredRun | None:
    entity = await session.scalar(
        select(orm.MatchZyRun)
        .where(orm.MatchZyRun.match_id == match_id, orm.MatchZyRun.retired.is_(None))
        .execution_options(populate_existing=True)
    )
    return _stored_run(entity) if entity is not None else None


async def get_issued_players(session: AsyncSession, run_id: int) -> list[IssuedPlayer]:
    entities = await session.scalars(
        select(orm.MatchZyRunPlayer)
        .where(orm.MatchZyRunPlayer.run_id == run_id)
        .order_by(orm.MatchZyRunPlayer.slot, orm.MatchZyRunPlayer.name)
    )
    return [
        IssuedPlayer(
            steam_id64=entity.steam_id64,
            slot=entity.slot,
            player_id=PlayerId(entity.player_id) if entity.player_id is not None else None,
            name=entity.name,
        )
        for entity in entities
    ]


async def allocate_run_id(session: AsyncSession) -> int:
    """The next run id, which MatchZy gets as the match id inside the config itself."""
    run_id = await session.scalar(
        select(func.nextval(func.pg_get_serial_sequence("matchzy_runs", "run_id")))
    )
    assert run_id is not None
    return int(run_id)


async def sql_insert_run(
    session: AsyncSession,
    *,
    run_id: int,
    tournament_id: TournamentId,
    match_id: MatchId,
    best_of: int,
    config: dict[str, Any],
    players: list[IssuedPlayer],
    created_by: UserId | None,
) -> None:
    session.add(
        orm.MatchZyRun(
            run_id=run_id,
            tournament_id=tournament_id,
            match_id=match_id,
            best_of=best_of,
            config=config,
            created_by=created_by,
        )
    )
    await session.flush()
    session.add_all(
        orm.MatchZyRunPlayer(
            run_id=run_id,
            steam_id64=player.steam_id64,
            slot=player.slot,
            player_id=player.player_id,
            name=player.name,
        )
        for player in players
    )
    await session.flush()


@dataclass(frozen=True, slots=True)
class StoredStats:
    """A game's statistics file, as kept: the config it was written for, and its digest."""

    run_id: int
    digest: str


@dataclass(frozen=True, slots=True)
class PlayerStatsRow:
    """A player's row of a statistics file, with whom it was attributed to."""

    steam_id64: int
    name: str
    team: str
    slot: int | None
    player_id: PlayerId | None
    counters: dict[str, int]


async def get_game_stats(
    session: AsyncSession, match_id: MatchId, game_number: int
) -> StoredStats | None:
    entity = await session.get(
        orm.MatchZyGameStats, (match_id, game_number), populate_existing=True
    )
    return StoredStats(run_id=entity.run_id, digest=entity.digest) if entity is not None else None


async def sql_insert_game_stats(
    session: AsyncSession,
    *,
    tournament_id: TournamentId,
    match_id: MatchId,
    game_number: int,
    run_id: int,
    digest: str,
    rows: list[PlayerStatsRow],
) -> None:
    """Keep a file as the statistics of a game that has none."""
    session.add(
        orm.MatchZyGameStats(
            match_id=match_id,
            game_number=game_number,
            tournament_id=tournament_id,
            run_id=run_id,
            digest=digest,
        )
    )
    await session.flush()
    session.add_all(
        orm.MatchZyPlayerStats(
            match_id=match_id,
            game_number=game_number,
            steam_id64=row.steam_id64,
            name=row.name,
            team=row.team,
            slot=row.slot,
            player_id=row.player_id,
            **row.counters,
        )
        for row in rows
    )
    await session.flush()


def _published_rows() -> Select[Any]:
    """
    Players' rows of the statistics of confirmed games in published rounds: what visitors may see.
    Every row joins its own game once.
    """
    return (
        select(orm.MatchZyPlayerStats)
        .join(
            orm.MatchZyGameStats,
            and_(
                orm.MatchZyGameStats.match_id == orm.MatchZyPlayerStats.match_id,
                orm.MatchZyGameStats.game_number == orm.MatchZyPlayerStats.game_number,
            ),
        )
        .join(
            orm.MatchGame,
            and_(
                orm.MatchGame.match_id == orm.MatchZyPlayerStats.match_id,
                orm.MatchGame.game_number == orm.MatchZyPlayerStats.game_number,
            ),
        )
        .join(orm.Match, orm.Match.id == orm.MatchGame.match_id)
        .join(orm.Round, orm.Round.id == orm.Match.round_id)
        .where(orm.Round.is_draft.is_(False))
    )


@dataclass(frozen=True, slots=True)
class PublishedRow:
    game_number: int
    slot: int | None
    player_id: PlayerId | None
    # The name the config listed the player with, when it listed them.
    issued_name: str | None
    # The player's name now, while they are in the directory.
    current_name: str | None
    # The name the server wrote.
    written_name: str
    counters: dict[str, int]


async def get_published_match_rows(
    session: AsyncSession, tournament_id: TournamentId, match_id: MatchId
) -> list[PublishedRow]:
    rows = await session.execute(
        _published_rows()
        .with_only_columns(
            orm.MatchZyPlayerStats.game_number,
            orm.MatchZyPlayerStats.slot,
            orm.MatchZyPlayerStats.player_id,
            orm.MatchZyRunPlayer.name,
            orm.Player.name,
            orm.MatchZyPlayerStats.name,
            *(getattr(orm.MatchZyPlayerStats, counter) for counter in MATCHZY_STAT_COUNTERS),
        )
        .outerjoin(
            orm.MatchZyRunPlayer,
            and_(
                orm.MatchZyRunPlayer.run_id == orm.MatchZyGameStats.run_id,
                orm.MatchZyRunPlayer.steam_id64 == orm.MatchZyPlayerStats.steam_id64,
            ),
        )
        .outerjoin(orm.Player, orm.Player.id == orm.MatchZyPlayerStats.player_id)
        .where(
            orm.MatchZyGameStats.tournament_id == tournament_id,
            orm.MatchZyPlayerStats.match_id == match_id,
        )
        .order_by(
            orm.MatchZyPlayerStats.game_number,
            orm.MatchZyPlayerStats.slot.nulls_last(),
            orm.MatchZyPlayerStats.kills.desc(),
            orm.MatchZyPlayerStats.deaths,
            orm.MatchZyPlayerStats.steam_id64,
        )
    )
    return [
        PublishedRow(
            game_number=game_number,
            slot=slot,
            player_id=PlayerId(player_id) if player_id is not None else None,
            issued_name=issued_name,
            current_name=current_name,
            written_name=written_name,
            counters=dict(zip(MATCHZY_STAT_COUNTERS, counters, strict=True)),
        )
        for game_number, slot, player_id, issued_name, current_name, written_name, *counters in rows
    ]


# The counters a tournament's leaderboard totals.
LEADERBOARD_COUNTERS = (
    "kills",
    "deaths",
    "assists",
    "damage",
    "head_shot_kills",
    "enemy4ks",
    "enemy5ks",
    "v1_wins",
    "v2_wins",
    "entry_wins",
)


@dataclass(frozen=True, slots=True)
class PlayerTotals:
    player_id: PlayerId
    name: str
    team_id: TeamId | None
    team_name: str | None
    games: int
    rounds: int
    # The damage and rounds of the games with rounds, which average damage is taken over.
    rated_damage: int
    rated_rounds: int
    counters: dict[str, int]


async def get_published_player_totals(
    session: AsyncSession, tournament_id: TournamentId
) -> list[PlayerTotals]:
    """The totals of every player the configs listed, over the games of published rounds."""
    rounds = orm.MatchGame.score1 + orm.MatchGame.score2
    lineup = aliased(orm.TournamentPlayer)
    rows = await session.execute(
        _published_rows()
        .with_only_columns(
            orm.Player.id,
            orm.Player.name,
            orm.Team.id,
            orm.Team.name,
            func.count(),
            func.sum(rounds),
            func.coalesce(func.sum(orm.MatchZyPlayerStats.damage).filter(rounds > 0), 0),
            func.coalesce(func.sum(rounds).filter(rounds > 0), 0),
            *(
                func.sum(getattr(orm.MatchZyPlayerStats, counter))
                for counter in LEADERBOARD_COUNTERS
            ),
        )
        .join(orm.Player, orm.Player.id == orm.MatchZyPlayerStats.player_id)
        .outerjoin(
            lineup,
            and_(lineup.tournament_id == tournament_id, lineup.player_id == orm.Player.id),
        )
        .outerjoin(orm.Team, orm.Team.id == lineup.team_id)
        .where(orm.MatchZyGameStats.tournament_id == tournament_id)
        .group_by(orm.Player.id, orm.Player.name, orm.Team.id, orm.Team.name)
    )
    totals = []
    for player_id, name, team_id, team_name, games, total_rounds, *sums in rows:
        rated_damage, rated_rounds, *counters = sums
        totals.append(
            PlayerTotals(
                player_id=PlayerId(player_id),
                name=name,
                team_id=TeamId(team_id) if team_id is not None else None,
                team_name=team_name,
                games=games,
                rounds=total_rounds,
                rated_damage=rated_damage,
                rated_rounds=rated_rounds,
                counters=dict(zip(LEADERBOARD_COUNTERS, counters, strict=True)),
            )
        )
    return totals
