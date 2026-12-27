"""
Players as they are stored. They are shared by every tournament.

The players of one tournament, with the teams they play for there, are in
`bracket.sql.participation`.
"""

import zlib
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from sqlalchemy import Select, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bracket import orm
from bracket.models.db.player import Player, PlayerBody, PlayerEntry, PlayerWithSteamId
from bracket.models.enums import TournamentStatus
from bracket.utils.id_types import PlayerId, TournamentId, UserId
from bracket.utils.types import ensure_utc, utc_now

# Namespace key for transaction-scoped advisory locks when bulk-creating players by name.
_PLAYER_NAME_LOCK_NAMESPACE = 7_700_001


@dataclass(frozen=True, slots=True)
class LockedPlayer:
    id: PlayerId
    name: str
    has_steam_id: bool


@dataclass(frozen=True, slots=True)
class PlayerParticipation:
    tournament_id: TournamentId
    tournament_name: str
    status: TournamentStatus


def _players_of_tournaments_run_by(viewer: UserId) -> Select[int]:
    """The players in the lineups of the tournaments the viewer organizes."""
    return (
        select(orm.TournamentPlayer.player_id)
        .join(
            orm.TournamentOrganizer,
            orm.TournamentOrganizer.tournament_id == orm.TournamentPlayer.tournament_id,
        )
        .where(orm.TournamentOrganizer.user_id == viewer)
    )


def _players_as_seen_by(viewer: UserId) -> Select[orm.Player, bool]:
    """Players, with whether the viewer may see their SteamIDs."""
    return (
        select(orm.Player, orm.Player.id.in_(_players_of_tournaments_run_by(viewer)))
        .order_by(orm.Player.name, orm.Player.id)
        .execution_options(populate_existing=True)
    )


def _as_seen(entity: orm.Player, steam_id_shown: bool) -> PlayerWithSteamId:
    return PlayerWithSteamId(
        id=PlayerId(entity.id),
        name=entity.name,
        created=ensure_utc(entity.created),
        has_steam_id=entity.steam_id64 is not None,
        steam_id64=(
            str(entity.steam_id64) if steam_id_shown and entity.steam_id64 is not None else None
        ),
    )


async def get_players(session: AsyncSession, viewer: UserId) -> list[PlayerWithSteamId]:
    """Every player by name, as the viewer may see them."""
    rows = await session.execute(_players_as_seen_by(viewer))
    return [_as_seen(entity, steam_id_shown) for entity, steam_id_shown in rows]


async def get_player(
    session: AsyncSession, player_id: PlayerId, viewer: UserId
) -> PlayerWithSteamId | None:
    row = (
        await session.execute(_players_as_seen_by(viewer).where(orm.Player.id == player_id))
    ).one_or_none()
    if row is None:
        return None
    entity, steam_id_shown = row
    return _as_seen(entity, steam_id_shown)


async def lock_player(session: AsyncSession, player_id: PlayerId) -> LockedPlayer | None:
    """Lock a player row for update and return its identity and whether a SteamID is saved."""
    row = (
        await session.execute(
            select(orm.Player.id, orm.Player.name, orm.Player.steam_id64.is_not(None))
            .where(orm.Player.id == player_id)
            .with_for_update()
        )
    ).one_or_none()
    if row is None:
        return None
    return LockedPlayer(id=PlayerId(row[0]), name=row[1], has_steam_id=bool(row[2]))


async def get_player_participations(
    session: AsyncSession, player_id: PlayerId
) -> list[PlayerParticipation]:
    """Every tournament whose lineup includes `player_id` (open and archived)."""
    rows = await session.execute(
        select(orm.Tournament.id, orm.Tournament.name, orm.Tournament.status)
        .join(orm.TournamentPlayer, orm.TournamentPlayer.tournament_id == orm.Tournament.id)
        .where(orm.TournamentPlayer.player_id == player_id)
        .order_by(orm.Tournament.name, orm.Tournament.id)
    )
    return [
        PlayerParticipation(
            tournament_id=TournamentId(tournament_id),
            tournament_name=name,
            status=status,
        )
        for tournament_id, name, status in rows
    ]


async def get_player_open_team_tournament_ids(
    session: AsyncSession, player_id: PlayerId
) -> set[TournamentId]:
    """Open tournaments containing any team whose roster lists `player_id`."""
    rows = await session.scalars(
        select(orm.TournamentTeam.tournament_id)
        .join(orm.TeamMember, orm.TeamMember.team_id == orm.TournamentTeam.team_id)
        .join(orm.Tournament, orm.Tournament.id == orm.TournamentTeam.tournament_id)
        .where(
            orm.TeamMember.player_id == player_id,
            orm.Tournament.status == TournamentStatus.OPEN,
        )
    )
    return {TournamentId(tournament_id) for tournament_id in rows}


async def lock_player_names(session: AsyncSession, names: Collection[str]) -> None:
    """
    Serialize concurrent bulk player creation for the same lowercase names using sorted
    transaction-scoped PostgreSQL advisory locks, preventing duplicate player rows.
    """
    # Convert unsigned CRC32 into signed 32-bit int expected by pg_advisory_xact_lock(int4, int4).
    keys = sorted({(zlib.crc32(name.lower().encode()) & 0xFFFFFFFF) - 2**31 for name in names})
    for key in keys:
        await session.execute(select(func.pg_advisory_xact_lock(_PLAYER_NAME_LOCK_NAMESPACE, key)))


async def count_players(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(orm.Player)) or 0)


async def get_existing_player_ids(
    session: AsyncSession, player_ids: Collection[PlayerId]
) -> set[PlayerId]:
    """Those of these players that exist."""
    if not player_ids:
        return set()
    return {
        PlayerId(player_id)
        for player_id in await session.scalars(
            select(orm.Player.id).where(orm.Player.id.in_(player_ids))
        )
    }


async def get_players_by_name(
    session: AsyncSession, names: Collection[str]
) -> dict[str, list[Player]]:
    """The players with these names, regardless of case. Keyed by the name in lowercase."""
    if not names:
        return {}
    entities = await session.scalars(
        select(orm.Player)
        .where(func.lower(orm.Player.name).in_({name.lower() for name in names}))
        .order_by(orm.Player.id)
    )
    players: defaultdict[str, list[Player]] = defaultdict(list)
    for entity in entities:
        players[entity.name.lower()].append(Player.model_validate(entity))
    return dict(players)


async def insert_players(session: AsyncSession, players: Sequence[PlayerEntry]) -> list[PlayerId]:
    now = utc_now()
    entities = [
        orm.Player(
            name=player.name,
            created=now,
            steam_id64=int(player.steam_id64) if player.steam_id64 is not None else None,
        )
        for player in players
    ]
    session.add_all(entities)
    await session.flush()
    return [PlayerId(entity.id) for entity in entities]


async def sql_update_player(session: AsyncSession, player_id: PlayerId, body: PlayerBody) -> bool:
    """Whether the player exists, and so was updated."""
    entity = await session.get(orm.Player, player_id)
    if entity is None:
        return False
    entity.name = body.name
    if body.changes_steam_id:
        entity.steam_id64 = int(body.steam_id64) if body.steam_id64 is not None else None
    await session.flush()
    return True


async def sql_delete_player(session: AsyncSession, player_id: PlayerId) -> None:
    """Delete a player who is not in any tournament's lineup."""
    await session.execute(delete(orm.Player).where(orm.Player.id == player_id))
