"""Players. They are shared by every tournament, where each plays for one of its teams."""

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from bracket.logic.limits import Limit, check_limit
from bracket.models.db.player import PlayerBody, PlayerEntry, PlayerWithSteamId
from bracket.models.enums import TournamentStatus
from bracket.sql.organizers import get_organized_tournament_ids
from bracket.sql.players import (
    count_players,
    get_player,
    get_player_open_team_tournament_ids,
    get_player_participations,
    insert_players,
    lock_player,
    sql_delete_player,
    sql_update_player,
)
from bracket.utils.cache import mark_tournaments_dirty
from bracket.utils.errors import (
    ForeignKey,
    UniqueIndex,
    check_foreign_key_violation,
    check_unique_constraint_violation,
    forbidden,
)
from bracket.utils.i18n import gettext
from bracket.utils.id_types import PlayerId, UserId
from bracket.utils.types import assert_some


async def create_players(session: AsyncSession, players: list[PlayerEntry]) -> list[PlayerId]:
    """Add players to the shared directory. A SteamID can belong to one player only."""
    check_limit(Limit.DIRECTORY_PLAYERS, await count_players(session), additions=len(players))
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
    locked = await lock_player(session, player_id)
    if locked is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=gettext("Could not find player with id {id}", id=player_id),
        )

    participations = await get_player_participations(session, player_id)
    open_team_tournaments = await get_player_open_team_tournament_ids(session, player_id)
    open_tournament_ids = {
        p.tournament_id for p in participations if p.status is TournamentStatus.OPEN
    } | open_team_tournaments
    all_tournament_ids = {p.tournament_id for p in participations} | open_team_tournaments

    if open_tournament_ids or (
        locked.has_steam_id and body.changes_steam_id and all_tournament_ids
    ):
        organized = await get_organized_tournament_ids(session, viewer)
        if not open_tournament_ids <= organized:
            raise forbidden(
                gettext("You can only edit a player in open tournaments that you organize.")
            )
        # Prevent blindly overwriting or clearing a SteamID that the viewer cannot see.
        if (
            locked.has_steam_id
            and body.changes_steam_id
            and all_tournament_ids
            and not (all_tournament_ids & organized)
        ):
            raise forbidden(
                gettext(
                    "You cannot change the SteamID of a player who only belongs to other "
                    "organizers' tournaments."
                )
            )

    with check_unique_constraint_violation({UniqueIndex.uq_players_steam_id64}):
        await sql_update_player(session, player_id, body)

    if all_tournament_ids:
        mark_tournaments_dirty(session, all_tournament_ids)

    return assert_some(await get_player(session, player_id, viewer))


async def delete_player(session: AsyncSession, player_id: PlayerId, viewer: UserId) -> None:
    """
    Delete a player who is not in any tournament's lineup (open or archived).

    Players listed as reserves on a team participating in an open tournament can only be deleted by
    an organizer of that tournament.
    """
    locked = await lock_player(session, player_id)
    if locked is None:
        return

    participations = await get_player_participations(session, player_id)
    if participations:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "{player} plays in {tournaments} and cannot be deleted.",
                player=locked.name,
                tournaments=", ".join(p.tournament_name for p in participations),
            ),
        )

    open_team_tournaments = await get_player_open_team_tournament_ids(session, player_id)
    if open_team_tournaments:
        organized = await get_organized_tournament_ids(session, viewer)
        if not open_team_tournaments <= organized:
            raise forbidden(
                gettext(
                    "You can only delete a player on teams in open tournaments that you organize."
                )
            )

    with check_foreign_key_violation({ForeignKey.tournament_players_player_id_fkey}):
        await sql_delete_player(session, player_id)
