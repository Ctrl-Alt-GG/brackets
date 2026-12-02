"""
Players, which every organizer shares. The players of one tournament are in
`bracket.routes.participation`.
"""

from fastapi import APIRouter

from bracket.config import config
from bracket.database import DbSession
from bracket.logic import players as player_logic
from bracket.models.db.player import PlayerBody, PlayerMultiBody
from bracket.routes.access import AuthenticatedUser
from bracket.routes.models import PlayersResponse, SinglePlayerResponse, SuccessResponse
from bracket.sql.players import get_players, sql_delete_player
from bracket.utils.id_types import PlayerId

router = APIRouter(prefix=config.api_prefix)


@router.get("/players", response_model=PlayersResponse)
async def get_all_players(session: DbSession, user: AuthenticatedUser) -> PlayersResponse:
    """
    Every player by name. The teams they are in come with the teams. A player's SteamID goes only
    to the organizers of the tournaments they play in; others learn that they have one, and the
    pages of tournaments show neither.
    """
    return PlayersResponse(data=await get_players(session, user.id))


@router.post("/players", response_model=SinglePlayerResponse)
async def create_player(
    session: DbSession, body: PlayerBody, user: AuthenticatedUser
) -> SinglePlayerResponse:
    return SinglePlayerResponse(data=await player_logic.create_player(session, body, user.id))


@router.post("/players_multi", response_model=SuccessResponse)
async def create_players(
    session: DbSession, body: PlayerMultiBody, _: AuthenticatedUser
) -> SuccessResponse:
    """One player per line. With `with_steam_ids`, each line also has the player's SteamID."""
    await player_logic.create_players(session, body.players)
    return SuccessResponse()


@router.put("/players/{player_id}", response_model=SinglePlayerResponse)
async def update_player(
    session: DbSession, player_id: PlayerId, body: PlayerBody, user: AuthenticatedUser
) -> SinglePlayerResponse:
    """
    Rename the player, or change their SteamID. Left out, the SteamID stays: an organizer who
    doesn't see it can still replace it.
    """
    return SinglePlayerResponse(
        data=await player_logic.update_player(session, player_id, body, user.id)
    )


@router.delete("/players/{player_id}", response_model=SuccessResponse)
async def delete_player(
    session: DbSession, player_id: PlayerId, _: AuthenticatedUser
) -> SuccessResponse:
    """Delete the player, who leaves their teams and the lineups of every tournament."""
    await sql_delete_player(session, player_id)
    return SuccessResponse()
