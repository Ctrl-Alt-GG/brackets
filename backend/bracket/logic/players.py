"""Players. They are shared by every tournament, where each plays for one of its teams."""

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from bracket.models.db.player import PlayerBody, PlayerEntry, PlayerWithSteamId
from bracket.sql.players import get_player, insert_players, sql_update_player
from bracket.utils.errors import UniqueIndex, check_unique_constraint_violation
from bracket.utils.i18n import gettext
from bracket.utils.id_types import PlayerId, UserId
from bracket.utils.types import assert_some


async def create_players(session: AsyncSession, players: list[PlayerEntry]) -> list[PlayerId]:
    """Add players to the shared directory. A SteamID can belong to one player only."""
    with check_unique_constraint_violation({UniqueIndex.uq_players_steam_id64}):
        return await insert_players(session, players)


async def create_player(
    session: AsyncSession, body: PlayerBody, viewer: UserId
) -> PlayerWithSteamId:
    [player_id] = await create_players(
        session, [PlayerEntry(name=body.name, steam_id64=body.steam_id64)]
    )
    return assert_some(await get_player(session, player_id, viewer))


async def update_player(
    session: AsyncSession, player_id: PlayerId, body: PlayerBody, viewer: UserId
) -> PlayerWithSteamId:
    with check_unique_constraint_violation({UniqueIndex.uq_players_steam_id64}):
        updated = await sql_update_player(session, player_id, body)
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=gettext("Could not find player with id {id}", id=player_id),
        )
    return assert_some(await get_player(session, player_id, viewer))
