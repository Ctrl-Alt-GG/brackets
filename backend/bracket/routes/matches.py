from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from bracket.config import config
from bracket.database import DbSession
from bracket.logic import results
from bracket.logic.matches import create_swiss_match, delete_swiss_match
from bracket.logic.planning.matches import delay_upcoming_matches, schedule_all_matches
from bracket.models.db.match import (
    MAX_BEST_OF,
    CorrectionReason,
    Match,
    MatchBody,
    MatchCreateBodyFrontend,
    MatchGameBody,
    MatchSeriesBody,
    ScheduleDelayBody,
)
from bracket.models.db.tournament import Tournament
from bracket.models.db.user import UserPublic
from bracket.routes.access import user_authenticated_for_tournament
from bracket.routes.models import (
    RESULT_CONFLICTS,
    MatchResultChangesResponse,
    MatchSeriesResponse,
    SingleMatchResponse,
    SuccessResponse,
)
from bracket.routes.resources import disallow_archived_tournament, match_dependency
from bracket.sql.results import get_match_result_changes
from bracket.utils.id_types import TournamentId

router = APIRouter(prefix=config.api_prefix)

TournamentOrganizer = Annotated[UserPublic, Depends(user_authenticated_for_tournament)]
OpenTournament = Annotated[Tournament, Depends(disallow_archived_tournament)]
LoadedMatch = Annotated[Match, Depends(match_dependency)]
GameNumber = Annotated[int, Path(ge=1, le=MAX_BEST_OF)]


@router.delete("/tournaments/{tournament_id}/matches/{match_id}", response_model=SuccessResponse)
async def delete_match(
    session: DbSession,
    _: TournamentOrganizer,
    tournament: OpenTournament,
    match: LoadedMatch,
) -> SuccessResponse:
    await delete_swiss_match(session, tournament, match)
    return SuccessResponse()


@router.post("/tournaments/{tournament_id}/matches", response_model=SingleMatchResponse)
async def create_match(
    session: DbSession,
    match_body: MatchCreateBodyFrontend,
    _: TournamentOrganizer,
    tournament: OpenTournament,
) -> SingleMatchResponse:
    return SingleMatchResponse(data=await create_swiss_match(session, tournament, match_body))


@router.post("/tournaments/{tournament_id}/schedule_matches", response_model=SuccessResponse)
async def schedule_matches(
    session: DbSession,
    tournament_id: TournamentId,
    _: TournamentOrganizer,
    __: OpenTournament,
) -> SuccessResponse:
    """
    Plan the schedule again. Every match starts with its round, unless its teams or their players
    play a match of another tournament then; it waits until they are free.
    """
    await schedule_all_matches(session, tournament_id)
    return SuccessResponse()


@router.post("/tournaments/{tournament_id}/delay_schedule", response_model=SuccessResponse)
async def delay_schedule(
    session: DbSession,
    tournament_id: TournamentId,
    body: ScheduleDelayBody,
    _: TournamentOrganizer,
    __: OpenTournament,
) -> SuccessResponse:
    """
    Move every round that hasn't been played yet, and everything after it, for an event that
    runs late. A negative number of minutes moves them earlier.
    """
    await delay_upcoming_matches(session, tournament_id, body.minutes)
    return SuccessResponse()


@router.put(
    "/tournaments/{tournament_id}/matches/{match_id}",
    response_model=SuccessResponse,
    responses=RESULT_CONFLICTS,
)
async def update_match_by_id(
    session: DbSession,
    match_body: MatchBody,
    _: TournamentOrganizer,
    tournament: OpenTournament,
    match: LoadedMatch,
) -> SuccessResponse:
    """
    Save a match's score and custom timing. Set `score_only` to leave timing untouched.
    A match scored per game takes its result from its
    games: its score here is an awarded walkover (`intent`), or 0-0 to take the award back.
    """
    await results.record_match_result(session, tournament, match, match_body)
    return SuccessResponse()


@router.put(
    "/tournaments/{tournament_id}/matches/{match_id}/series",
    response_model=MatchSeriesResponse,
    responses=RESULT_CONFLICTS,
)
async def update_match_series(
    session: DbSession,
    body: MatchSeriesBody,
    _: TournamentOrganizer,
    tournament: OpenTournament,
    match: LoadedMatch,
) -> MatchSeriesResponse:
    """
    Give the match a series length of its own, or `null` for its stage item's. Once the match is
    being played, it keeps the length it is played with.
    """
    return MatchSeriesResponse(
        data=await results.set_series_length(session, tournament, match, body)
    )


@router.put(
    "/tournaments/{tournament_id}/matches/{match_id}/games/{game_number}",
    response_model=MatchSeriesResponse,
    responses=RESULT_CONFLICTS,
)
async def save_match_game(
    session: DbSession,
    game_number: GameNumber,
    body: MatchGameBody,
    _: TournamentOrganizer,
    tournament: OpenTournament,
    match: LoadedMatch,
) -> MatchSeriesResponse:
    """
    Confirm the next game of the match's series with its final score, or correct a confirmed one.
    The series result follows from the games.
    """
    return MatchSeriesResponse(
        data=await results.save_game(session, tournament, match, game_number, body)
    )


@router.delete(
    "/tournaments/{tournament_id}/matches/{match_id}/games/{game_number}",
    response_model=MatchSeriesResponse,
    responses=RESULT_CONFLICTS,
)
async def retract_match_game(
    session: DbSession,
    game_number: GameNumber,
    expected_revision: Annotated[int, Query()],
    _: TournamentOrganizer,
    tournament: OpenTournament,
    match: LoadedMatch,
    acknowledged_impact: Annotated[str | None, Query()] = None,
    reason: Annotated[CorrectionReason | None, Query()] = None,
) -> MatchSeriesResponse:
    """Take back the last confirmed game, with the series result it decided."""
    return MatchSeriesResponse(
        data=await results.retract_game(
            session,
            tournament,
            match,
            game_number,
            expected_revision=expected_revision,
            acknowledged_impact=acknowledged_impact,
            reason=reason,
        )
    )


@router.get(
    "/tournaments/{tournament_id}/matches/{match_id}/changes",
    response_model=MatchResultChangesResponse,
)
async def get_match_changes(
    session: DbSession,
    tournament_id: TournamentId,
    _: TournamentOrganizer,
    match: LoadedMatch,
) -> MatchResultChangesResponse:
    """The correction history recorded for this match, newest entry first."""
    return MatchResultChangesResponse(
        data=await get_match_result_changes(session, tournament_id, match.id)
    )
