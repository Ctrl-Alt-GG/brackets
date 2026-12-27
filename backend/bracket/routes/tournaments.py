from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, UploadFile
from starlette import status
from starlette.responses import FileResponse, Response

from bracket.config import config
from bracket.database import DbSession, session_scope
from bracket.logic import tournaments as tournament_logic
from bracket.logic.tournaments import get_tournament_details
from bracket.models.db.tournament import (
    Tournament,
    TournamentBody,
    TournamentChangeStatusBody,
    TournamentWithAccess,
)
from bracket.models.db.tournament_details import TournamentAccess
from bracket.models.db.user import UserPublic
from bracket.models.enums import TournamentStatus
from bracket.routes.access import (
    AuthenticatedUser,
    CredentialsDependency,
    authenticate_tournament_or_public,
    user_authenticated_for_cached_dashboard,
    user_authenticated_for_tournament,
    user_authenticated_or_rate_limited_list_visitor,
    user_authenticated_or_rate_limited_visitor,
    user_owns_tournament,
)
from bracket.routes.models import (
    SuccessResponse,
    TournamentAccessResponse,
    TournamentDetailsResponse,
    TournamentResponse,
    TournamentsResponse,
    TournamentWorkspaceResponse,
)
from bracket.routes.resources import disallow_archived_tournament
from bracket.sql.organizers import get_organized_tournament_ids
from bracket.sql.tournaments import (
    TournamentFilter,
    public_tournament_id,
    sql_get_tournament,
    sql_get_tournament_by_endpoint_name,
    sql_get_visible_tournaments,
    sql_update_tournament_logo,
)
from bracket.utils.cache import cache
from bracket.utils.i18n import gettext
from bracket.utils.id_types import TournamentId
from bracket.utils.rate_limit import enforce_cached_visitor_read_limit
from bracket.utils.uploads import (
    UploadFolder,
    get_logo_response,
    remove_existing_upload,
    store_validated_image_upload,
)

router = APIRouter(prefix=config.api_prefix)

TournamentOrganizer = Annotated[UserPublic, Depends(user_authenticated_for_tournament)]
TournamentOwner = Annotated[UserPublic, Depends(user_owns_tournament)]
CachedOrganizerOrVisitor = Annotated[
    UserPublic | None, Depends(user_authenticated_for_cached_dashboard)
]
RateLimitedOrganizerOrVisitor = Annotated[
    UserPublic | None, Depends(user_authenticated_or_rate_limited_visitor)
]

# How long the Details pages of a tournament are served from the shared cache. Mutations
# invalidate the entry immediately after commit.
DETAILS_CACHE_SECONDS = 5


@cache(ttl=DETAILS_CACHE_SECONDS, key="bracket:cache:tournament:details:{tournament_id}", lock=True)
async def get_tournament_details_json(tournament_id: TournamentId) -> bytes:
    """
    The answer of the details endpoint, ready to send.

    Shared across workers via Redis in production. Requests that arrive during a cache miss wait
    for one load so the database does the work once however many visitors are watching.
    """
    async with session_scope(read_only=True) as session:
        details = await get_tournament_details(session, tournament_id)
    return TournamentDetailsResponse(data=details).model_dump_json().encode()


def missing_link(endpoint: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=gettext('No tournament has the Details link "{link}"', link=endpoint),
    )


@router.get("/tournaments/by-link/{endpoint}/details", response_model=TournamentDetailsResponse)
async def get_tournament_details_by_link(
    request: Request, endpoint: str, response: Response, credentials: CredentialsDependency
) -> Response:
    """Resolve the public link each time, even while the tournament's details are cached."""
    async with session_scope(read_only=True) as session:
        tournament_id = await public_tournament_id(session, endpoint)
        if tournament_id is None:
            raise missing_link(endpoint)
        user = await authenticate_tournament_or_public(
            session, tournament_id, response, credentials
        )
    if user is None:
        await enforce_cached_visitor_read_limit(request)
    return Response(
        content=await get_tournament_details_json(tournament_id), media_type="application/json"
    )


@router.get("/tournaments/{tournament_id}/details", response_model=TournamentDetailsResponse)
async def get_tournament_details_by_id(
    tournament_id: TournamentId,
    _: Annotated[UserPublic | None, Depends(user_authenticated_for_cached_dashboard)],
) -> Response:
    """
    Everything the Details pages of a tournament show, in one answer: the tournament, its stages
    without draft rounds, players, teams, rankings and standings.

    It can be a few seconds old.
    """
    return Response(
        content=await get_tournament_details_json(tournament_id), media_type="application/json"
    )


@router.get("/tournaments/{tournament_id}/workspace", response_model=TournamentWorkspaceResponse)
async def get_tournament_workspace(
    session: DbSession, tournament_id: TournamentId, _: TournamentOrganizer
) -> TournamentWorkspaceResponse:
    """
    Everything the organizers' pages of a tournament show, in one answer from one snapshot: the
    stages with their draft rounds, players, teams, rankings, standings, what the stages' slots
    can take and who would advance into the next stage.
    """
    return TournamentWorkspaceResponse(
        data=await tournament_logic.get_tournament_workspace(session, tournament_id)
    )


@router.get("/tournaments/{tournament_id}/access", response_model=TournamentAccessResponse)
async def get_tournament_access(
    user: RateLimitedOrganizerOrVisitor,
) -> TournamentAccessResponse:
    """Whether whoever asks can manage the tournament, or only follow it."""
    return TournamentAccessResponse(data=TournamentAccess(can_manage=user is not None))


@router.get("/tournaments/{tournament_id}", response_model=TournamentResponse)
async def get_tournament(
    session: DbSession, tournament_id: TournamentId, _: RateLimitedOrganizerOrVisitor
) -> TournamentResponse:
    return TournamentResponse(data=await sql_get_tournament(session, tournament_id))


@router.get("/tournaments", response_model=TournamentsResponse)
async def get_tournaments(
    session: DbSession,
    user: Annotated[UserPublic | None, Depends(user_authenticated_or_rate_limited_list_visitor)],
    filter_: TournamentFilter = "OPEN",
    endpoint_name: str | None = None,
) -> TournamentsResponse:
    """
    The tournaments that everyone may see, and for an organizer also those they run, with whether
    the one who asks can manage each.

    With `endpoint_name`, only the tournament whose Details link that is.
    """
    managed_ids = (
        await get_organized_tournament_ids(session, user.id) if user is not None else set()
    )
    if endpoint_name is not None:
        tournament = await sql_get_tournament_by_endpoint_name(session, endpoint_name)
        if tournament is None:
            raise missing_link(endpoint_name)
        tournaments_ = [tournament]
    else:
        tournaments_ = await sql_get_visible_tournaments(
            session, user.id if user is not None else None, filter_
        )

    return TournamentsResponse(
        data=[
            TournamentWithAccess(**tournament.model_dump(), can_manage=tournament.id in managed_ids)
            for tournament in tournaments_
        ]
    )


@router.put("/tournaments/{tournament_id}", response_model=SuccessResponse)
async def update_tournament_by_id(
    session: DbSession,
    tournament_body: TournamentBody,
    _: TournamentOrganizer,
    tournament: Annotated[Tournament, Depends(disallow_archived_tournament)],
) -> SuccessResponse:
    await tournament_logic.update_tournament(session, tournament, tournament_body)
    return SuccessResponse()


@router.delete("/tournaments/{tournament_id}", response_model=SuccessResponse)
async def delete_tournament(
    session: DbSession,
    tournament_id: TournamentId,
    background_tasks: BackgroundTasks,
    _: TournamentOwner,
) -> SuccessResponse:
    """Delete the tournament with everything in it. Its teams and players stay."""
    logo_path = await tournament_logic.delete_tournament(session, tournament_id)
    # Background tasks run after the response, so the deletion is committed by then.
    background_tasks.add_task(remove_existing_upload, UploadFolder.TOURNAMENT_LOGOS, logo_path)
    return SuccessResponse()


@router.post("/tournaments/{tournament_id}/change-status", response_model=SuccessResponse)
async def change_status(
    session: DbSession,
    tournament_id: TournamentId,
    body: TournamentChangeStatusBody,
    _: TournamentOrganizer,
) -> SuccessResponse:
    """
    Archive the tournament, which keeps its lineups as they are, or reopen it. A reopened
    tournament's lineups follow its teams' rosters again.
    """
    await tournament_logic.change_tournament_status(
        session, await sql_get_tournament(session, tournament_id), body.status
    )
    return SuccessResponse()


@router.post("/tournaments", response_model=TournamentResponse)
async def create_tournament(
    session: DbSession, tournament_to_insert: TournamentBody, user: AuthenticatedUser
) -> TournamentResponse:
    return TournamentResponse(
        data=await tournament_logic.create_tournament(session, tournament_to_insert, user)
    )


@router.post("/tournaments/{tournament_id}/logo")
async def upload_logo(
    session: DbSession,
    tournament_id: TournamentId,
    background_tasks: BackgroundTasks,
    _: TournamentOrganizer,
    __: Annotated[Tournament, Depends(disallow_archived_tournament)],
    file: UploadFile | None = None,
) -> TournamentResponse:
    upload = (
        await store_validated_image_upload(file, UploadFolder.TOURNAMENT_LOGOS, session)
        if file
        else None
    )
    previous_logo = await sql_update_tournament_logo(
        session, tournament_id, upload.filename if upload else None
    )
    # Background tasks run after the response, so the new logo is committed by then. When the
    # transaction fails, there is no response and the previous logo stays.
    background_tasks.add_task(remove_existing_upload, UploadFolder.TOURNAMENT_LOGOS, previous_logo)
    return TournamentResponse(data=await sql_get_tournament(session, tournament_id))


@router.get("/tournaments/{tournament_id}/logo")
async def get_tournament_logo(
    session: DbSession, tournament_id: TournamentId, _: CachedOrganizerOrVisitor
) -> FileResponse:
    tournament = await sql_get_tournament(session, tournament_id)
    is_public = tournament.dashboard_public or tournament.status is TournamentStatus.OPEN
    return await get_logo_response(
        UploadFolder.TOURNAMENT_LOGOS, tournament.logo_path, public=is_public
    )
