"""
Players as they are stored. They are shared by every tournament.

The players of one tournament, with the teams they play for there, are in
`bracket.sql.participation`.
"""

from collections import defaultdict
from collections.abc import Collection, Sequence

from heliclockter import datetime_utc
from sqlalchemy import Select, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bracket import orm
from bracket.models.db.player import Player, PlayerBody, PlayerEntry, PlayerWithSteamId
from bracket.utils.id_types import PlayerId, UserId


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
        created=datetime_utc.from_datetime(entity.created),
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
    entities = [
        orm.Player(
            name=player.name,
            created=datetime_utc.now(),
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
    """Delete the player, who leaves every team and every tournament's lineup."""
    await session.execute(delete(orm.Player).where(orm.Player.id == player_id))
