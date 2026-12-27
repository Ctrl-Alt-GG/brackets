"""
Teams and their rosters. Teams are shared by every tournament.

A roster change reaches the team's open tournaments: their lineups follow it, and their schedules
are planned again, as a player who joins can play elsewhere at the planned times. Archived
tournaments keep their lineups. Such a command locks the team, then its open tournaments by id
(`bracket.logic.participation` explains why that order can't deadlock).
"""

from fastapi import HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from bracket.logic.limits import Limit, check_limit
from bracket.logic.participation import follow_rosters
from bracket.logic.planning.matches import schedule_all_matches
from bracket.models.db.team import TeamBody, TeamWithMembers
from bracket.models.db.user import UserPublic
from bracket.sql.organizers import get_organized_tournament_ids
from bracket.sql.participation import LineupScope, lock_open_tournaments_for_team
from bracket.sql.teams import (
    count_teams,
    get_team_tournament_ids,
    get_teams_with_members,
    lock_team,
    lock_team_for_logo,
    roster_members,
    sql_create_team,
    sql_delete_team,
    sql_rename_team,
    sql_replace_team_members,
    sql_update_team_logo,
)
from bracket.sql.validation import validate_player_ids
from bracket.utils.cache import mark_tournaments_dirty
from bracket.utils.errors import ForeignKey, check_foreign_key_violation, forbidden
from bracket.utils.i18n import gettext
from bracket.utils.id_types import TeamId, TournamentId
from bracket.utils.uploads import UploadFolder, store_validated_image_upload


def _team_not_found(team_id: TeamId) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=gettext("Could not find team with id {id}", id=team_id),
    )


async def get_team_with_members(session: AsyncSession, team_id: TeamId) -> TeamWithMembers:
    teams = await get_teams_with_members(session, team_id)
    if not teams:
        raise _team_not_found(team_id)
    return teams[0]


async def _check_roster(session: AsyncSession, body: TeamBody) -> None:
    check_limit(Limit.PLAYERS, 0, additions=len(body.members))
    await validate_player_ids(session, {member.player_id for member in body.members})


async def _require_team_open_tournaments_access(
    session: AsyncSession, open_tournament_ids: set[TournamentId], user: UserPublic
) -> None:
    if open_tournament_ids:
        organized = await get_organized_tournament_ids(session, user.id)
        if not open_tournament_ids <= organized:
            raise forbidden(
                gettext("You can only edit a team in open tournaments that you organize.")
            )


async def create_team(session: AsyncSession, body: TeamBody, user: UserPublic) -> TeamWithMembers:
    """A new team takes part in no tournament yet, so its roster reaches no lineup."""
    del user
    check_limit(Limit.DIRECTORY_TEAMS, await count_teams(session))
    await _check_roster(session, body)
    team_id = await sql_create_team(session, body.name)
    await sql_replace_team_members(session, team_id, body.members)
    return await get_team_with_members(session, team_id)


async def update_team(
    session: AsyncSession, team_id: TeamId, body: TeamBody, user: UserPublic
) -> TeamWithMembers:
    """Rename the team and replace its roster."""
    await _check_roster(session, body)
    name = await lock_team(session, team_id)
    if name is None:
        raise _team_not_found(team_id)
    open_tournament_ids = await get_team_tournament_ids(session, team_id, only_open=True)
    await _require_team_open_tournaments_access(session, open_tournament_ids, user)

    current = await roster_members(session, team_id)
    proposed = {member.player_id: member.active for member in body.members}
    active_changed = {player for player, active in current.items() if active} != {
        player for player, active in proposed.items() if active
    }
    tournament_ids = (
        await lock_open_tournaments_for_team(session, team_id) if active_changed else []
    )
    if name != body.name:
        await sql_rename_team(session, team_id, body.name)
    if current != proposed:
        await sql_replace_team_members(session, team_id, body.members)
    if tournament_ids:
        await follow_rosters(session, LineupScope.of_teams({team_id}))
        for tournament_id in tournament_ids:
            await schedule_all_matches(session, tournament_id)

    all_tournaments = await get_team_tournament_ids(session, team_id)
    if all_tournaments:
        mark_tournaments_dirty(session, all_tournaments)
    return await get_team_with_members(session, team_id)


async def update_team_logo(
    session: AsyncSession, team_id: TeamId, file: UploadFile | None, user: UserPublic
) -> tuple[TeamWithMembers, str | None]:
    """
    Replace or remove a team's logo under its row lock. Locks and verifies organizer permissions
    before decoding or storing image bytes. Returns `(team, previous_logo_path)`.
    """
    locked = await lock_team_for_logo(session, team_id)
    if locked is None:
        raise _team_not_found(team_id)
    open_tournament_ids = await get_team_tournament_ids(session, team_id, only_open=True)
    await _require_team_open_tournaments_access(session, open_tournament_ids, user)
    upload = (
        await store_validated_image_upload(file, UploadFolder.TEAM_LOGOS, session) if file else None
    )
    previous = await sql_update_team_logo(session, team_id, upload.filename if upload else None)
    all_tournaments = await get_team_tournament_ids(session, team_id)
    if all_tournaments:
        mark_tournaments_dirty(session, all_tournaments)
    return await get_team_with_members(session, team_id), previous


async def delete_team(session: AsyncSession, team_id: TeamId) -> str | None:
    """Delete a team that takes part in no tournament, with its roster. Returns its logo path."""
    locked = await lock_team_for_logo(session, team_id)
    if locked is None:
        raise _team_not_found(team_id)
    _, logo_path = locked
    team = await get_team_with_members(session, team_id)
    if team.participations:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "{team} takes part in {tournaments}. Remove it from those tournaments first.",
                team=team.name,
                tournaments=", ".join(
                    participation.tournament_name for participation in team.participations
                ),
            ),
        )
    # It can join a tournament in the meantime.
    with check_foreign_key_violation({ForeignKey.tournament_teams_team_id_fkey}):
        await sql_delete_team(session, team.id)
    return logo_path
