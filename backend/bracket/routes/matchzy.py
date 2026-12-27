"""
MatchZy: a tournament's settings for it, the configs its game servers load, and the statistics
files they send back.

Organizers use these routes with their session. Game servers have no session: they send a
credential in the `X-Bracket-Key` header, which only reads one issued config or sends statistics
files. Every refusal of a server's request for want of a fitting key answers the same 403.
"""

from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Depends,
    Form,
    Header,
    HTTPException,
    Path,
    Query,
    Request,
    UploadFile,
)
from starlette.responses import JSONResponse, Response

from bracket.config import config
from bracket.database import DbSession, session_scope
from bracket.logic.matchzy import configs, settings, statistics, uploads
from bracket.models.db.match import MAX_BEST_OF, Match
from bracket.models.db.matchzy import (
    SERVER_KEY_HEADER,
    MatchZyConfirmBody,
    MatchZyRunBody,
    MatchZySettingsBody,
)
from bracket.models.db.tournament import Tournament
from bracket.models.db.user import UserPublic
from bracket.routes.access import (
    user_authenticated_for_cached_dashboard,
    user_authenticated_for_tournament,
)
from bracket.routes.models import (
    MatchScoreboardResponse,
    MatchSeriesResponse,
    MatchZyCommandResponse,
    MatchZyPreparationResponse,
    MatchZyRunResponse,
    MatchZyServerKeyResponse,
    MatchZySettingsResponse,
    PlayerLeaderboardResponse,
    ProblemResponse,
    ResultConflictResponse,
    SavedStatisticsResponse,
    StatsProblemResponse,
    SuccessResponse,
)
from bracket.routes.resources import disallow_archived_tournament, match_dependency, not_found
from bracket.sql.matches import get_published_match
from bracket.sql.tournaments import lock_tournament
from bracket.utils.cache import cache
from bracket.utils.i18n import gettext_noop
from bracket.utils.id_types import MatchId, TournamentId
from bracket.utils.logging import log_value, logger
from bracket.utils.rate_limit import get_remote_address, rate_limit

router = APIRouter(prefix=config.api_prefix)

TournamentOrganizer = Annotated[UserPublic, Depends(user_authenticated_for_tournament)]
OpenTournament = Annotated[Tournament, Depends(disallow_archived_tournament)]
CachedReader = Annotated[UserPublic | None, Depends(user_authenticated_for_cached_dashboard)]
LoadedMatch = Annotated[Match, Depends(match_dependency)]
RunId = Annotated[int, Path(ge=1, le=2_147_483_647)]
GameNumber = Annotated[int, Path(ge=1, le=MAX_BEST_OF)]
ServerKey = Annotated[str | None, Header(alias=SERVER_KEY_HEADER)]
# Game servers are few, and retry on their own: this bounds what a wrong key can try. Visitors'
# reads have a limit of their own.
SERVER_RATE_LIMIT = Depends(rate_limit("120/minute"))
# Credentials and configs stay out of shared caches and the browser's history of answers.
PRIVATE = {"Cache-Control": "private, no-store"}


def private(response: Response) -> None:
    response.headers.update(PRIVATE)


Private = Depends(private)


@router.get("/tournaments/{tournament_id}/matchzy", response_model=MatchZySettingsResponse)
async def get_matchzy_settings(
    session: DbSession, tournament_id: TournamentId, _: TournamentOrganizer
) -> MatchZySettingsResponse:
    return MatchZySettingsResponse(data=await settings.get_matchzy_settings(session, tournament_id))


@router.put("/tournaments/{tournament_id}/matchzy", response_model=MatchZySettingsResponse)
async def save_matchzy_settings(
    session: DbSession,
    tournament_id: TournamentId,
    body: MatchZySettingsBody,
    _: TournamentOrganizer,
    __: OpenTournament,
) -> MatchZySettingsResponse:
    """
    Save the settings and enable MatchZy. Enabling it issues new credentials; configs issued before
    keep the settings they were issued with.
    """
    return MatchZySettingsResponse(
        data=await settings.save_matchzy_settings(session, tournament_id, body)
    )


@router.delete("/tournaments/{tournament_id}/matchzy", response_model=SuccessResponse)
async def disable_matchzy(
    session: DbSession, tournament_id: TournamentId, _: TournamentOrganizer, __: OpenTournament
) -> SuccessResponse:
    """
    Disable MatchZy: servers can no longer load configs or send statistics, with any credential.
    Settings, configs and statistics stay.
    """
    await settings.disable_matchzy(session, tournament_id)
    return SuccessResponse()


@router.get(
    "/tournaments/{tournament_id}/matchzy/server_key",
    response_model=MatchZyServerKeyResponse,
    dependencies=[Private],
)
async def get_matchzy_server_key(
    session: DbSession, tournament_id: TournamentId, _: TournamentOrganizer
) -> MatchZyServerKeyResponse:
    """The key that the tournament's servers send statistics files with, and where to."""
    return MatchZyServerKeyResponse(data=await settings.reveal_server_key(session, tournament_id))


@router.post(
    "/tournaments/{tournament_id}/matchzy/server_key",
    response_model=MatchZyServerKeyResponse,
    dependencies=[Private],
)
async def rotate_matchzy_server_key(
    session: DbSession,
    tournament_id: TournamentId,
    user: TournamentOrganizer,
    __: OpenTournament,
) -> MatchZyServerKeyResponse:
    """
    Replace every credential of the tournament's servers: the upload key, and the read tokens of
    the copied load commands.
    """
    rotated = await settings.rotate_server_key(session, tournament_id)
    logger.info(
        "Security event: user %s rotated MatchZy server keys for tournament %s",
        user.id,
        log_value(tournament_id),
    )
    return MatchZyServerKeyResponse(data=rotated)


@router.get(
    "/tournaments/{tournament_id}/matches/{match_id}/matchzy",
    response_model=MatchZyPreparationResponse,
)
async def get_match_matchzy(
    session: DbSession, tournament_id: TournamentId, _: TournamentOrganizer, match: LoadedMatch
) -> MatchZyPreparationResponse:
    """
    Whether the match is ready for a config, what that config would list, and the config issued
    for it, if any.
    """
    return MatchZyPreparationResponse(
        data=await configs.prepare_match(session, tournament_id, match)
    )


@router.post(
    "/tournaments/{tournament_id}/matches/{match_id}/matchzy/runs",
    response_model=MatchZyRunResponse,
    responses={409: {"model": ProblemResponse}},
)
async def issue_matchzy_run(
    session: DbSession,
    body: MatchZyRunBody,
    _: TournamentOrganizer,
    tournament: OpenTournament,
    match: LoadedMatch,
) -> MatchZyRunResponse:
    """
    Issue the config that was reviewed, under a new run id. The same config again returns the one
    issued; replacing it with another needs `replace`, and is only possible before play starts.
    """
    return MatchZyRunResponse(data=await configs.issue_run(session, tournament, match, body))


@router.get(
    "/tournaments/{tournament_id}/matches/{match_id}/matchzy/runs/{run_id}/config",
    response_class=JSONResponse,
    responses={200: {"content": {"application/json": {}}}},
)
async def download_matchzy_config(
    session: DbSession,
    tournament_id: TournamentId,
    run_id: RunId,
    _: TournamentOrganizer,
    match: LoadedMatch,
) -> JSONResponse:
    """The config exactly as issued, as a file to load on a server with `matchzy_loadmatch`."""
    run = await configs.get_match_run(session, tournament_id, match.id, run_id)
    return JSONResponse(
        run.config,
        headers=PRIVATE | {"Content-Disposition": f'attachment; filename="match_{run_id}.json"'},
    )


@router.get(
    "/tournaments/{tournament_id}/matches/{match_id}/matchzy/runs/{run_id}/command",
    response_model=MatchZyCommandResponse,
    dependencies=[Private],
)
async def get_matchzy_command(
    session: DbSession,
    tournament_id: TournamentId,
    run_id: RunId,
    _: TournamentOrganizer,
    match: LoadedMatch,
) -> MatchZyCommandResponse:
    """The console command that makes a server load the match's current config."""
    return MatchZyCommandResponse(
        data=await configs.get_run_command(session, tournament_id, match.id, run_id)
    )


@router.get(
    "/matchzy/tournaments/{tournament_id}/runs/{run_id}/config",
    response_class=JSONResponse,
    responses={200: {"content": {"application/json": {}}}, 403: {"model": ProblemResponse}},
    dependencies=[SERVER_RATE_LIMIT],
)
async def load_matchzy_config(
    request: Request,
    session: DbSession,
    tournament_id: TournamentId,
    run_id: RunId,
    key: ServerKey = None,
) -> JSONResponse:
    """
    The issued config, for a game server that sends the config's read token. It can be loaded
    until a game of the match is confirmed or its result recorded, and while it is the match's
    current config.
    """
    try:
        loaded: dict[str, Any] = await configs.load_config_for_server(
            session, tournament_id, run_id, key
        )
    except HTTPException:
        logger.info(
            "Security event: refused MatchZy config load for tournament %s run %s from %s",
            log_value(tournament_id),
            log_value(run_id),
            log_value(get_remote_address(request)),
        )
        raise
    return JSONResponse(loaded, headers=PRIVATE)


async def stats_server(
    request: Request, tournament_id: TournamentId, session: DbSession, key: ServerKey = None
) -> None:
    """A game server, or a script on it, with the tournament's upload key."""
    # Commands lock the tournament before they check who asks.
    if (
        key is None
        or not await lock_tournament(session, tournament_id)
        or not await configs.accepts_upload_key(session, tournament_id, key)
    ):
        logger.info(
            "Security event: refused MatchZy stats upload for tournament %s from %s",
            log_value(tournament_id),
            log_value(get_remote_address(request)),
        )
        raise configs.refused_to_server()


@router.post(
    "/tournaments/{tournament_id}/matchzy/stats",
    response_model=SavedStatisticsResponse,
    responses={
        400: {"model": StatsProblemResponse},
        403: {"model": ProblemResponse},
        409: {"model": StatsProblemResponse},
        413: {"model": ProblemResponse},
    },
    # The rate limit counts before anything is looked up.
    dependencies=[SERVER_RATE_LIMIT, Depends(stats_server)],
)
async def receive_matchzy_stats(
    session: DbSession, tournament_id: TournamentId, file: UploadFile
) -> SavedStatisticsResponse:
    """
    A statistics file that MatchZy wrote after a map, from a game server. It becomes the
    statistics of its game at once, which visitors see when the game's score is confirmed. The
    file names its match and map, so this needs nothing else. The same file again changes nothing;
    another file for a game that has statistics is refused, and so is one for a game whose score
    is confirmed: organizers send that with the score.
    """
    return SavedStatisticsResponse(
        data=await uploads.receive_server_stats(session, tournament_id, await file.read())
    )


@router.post(
    "/tournaments/{tournament_id}/matches/{match_id}/games/{game_number}/matchzy/confirm",
    response_model=MatchSeriesResponse,
    responses={
        400: {"model": StatsProblemResponse},
        409: {"model": ResultConflictResponse | StatsProblemResponse},
        413: {"model": ProblemResponse},
    },
)
async def confirm_matchzy_game(
    session: DbSession,
    game_number: GameNumber,
    body: Annotated[MatchZyConfirmBody, Form()],
    file: UploadFile,
    _: TournamentOrganizer,
    tournament: OpenTournament,
    match: LoadedMatch,
) -> MatchSeriesResponse:
    """
    Confirm a game with its score and its statistics file, or give a confirmed game its file. The
    score and the statistics are saved together, or not at all. Other statistics of the game are
    only replaced with `replace`.
    """
    return MatchSeriesResponse(
        data=await uploads.confirm_game_with_stats(
            session, tournament, match, game_number, body, await file.read()
        )
    )


@router.delete(
    "/tournaments/{tournament_id}/matches/{match_id}/games/{game_number}/stats",
    response_model=MatchSeriesResponse,
    responses={409: {"model": ResultConflictResponse}},
)
async def remove_matchzy_stats(
    session: DbSession,
    game_number: GameNumber,
    expected_revision: Annotated[int, Query()],
    _: TournamentOrganizer,
    tournament: OpenTournament,
    match: LoadedMatch,
) -> MatchSeriesResponse:
    """Drop the statistics of a game, confirmed or not. The game's score and the series stay."""
    return MatchSeriesResponse(
        data=await uploads.remove_game_stats(
            session, tournament, match.id, game_number, expected_revision=expected_revision
        )
    )


# Shared across workers via Redis in production. Mutations to the tournament, its teams, or its
# players invalidate these keys immediately after commit.
STATS_CACHE_SECONDS = 30


@cache(
    ttl=STATS_CACHE_SECONDS,
    key="bracket:cache:tournament:{tournament_id}:scoreboard:{match_id}",
    lock=True,
    condition="not_none",
)
async def get_scoreboard_json(tournament_id: TournamentId, match_id: MatchId) -> bytes | None:
    """A match's scoreboard, ready to send, or `None` for a match that isn't published."""
    async with session_scope(read_only=True) as session:
        match = await get_published_match(session, tournament_id, match_id)
        if match is None:
            return None
        scoreboard = await statistics.get_match_scoreboard(session, tournament_id, match)
    return MatchScoreboardResponse(data=scoreboard).model_dump_json().encode()


@cache(
    ttl=STATS_CACHE_SECONDS,
    key="bracket:cache:tournament:{tournament_id}:leaderboard",
    lock=True,
)
async def get_leaderboard_json(tournament_id: TournamentId) -> bytes:
    """The tournament's leaderboard, ready to send."""
    async with session_scope(read_only=True) as session:
        leaderboard = await statistics.get_player_leaderboard(session, tournament_id)
    return PlayerLeaderboardResponse(data=leaderboard).model_dump_json().encode()


@router.get(
    "/tournaments/{tournament_id}/matches/{match_id}/scoreboard",
    response_model=MatchScoreboardResponse,
)
async def get_match_scoreboard(
    tournament_id: TournamentId, match_id: MatchId, _: CachedReader
) -> Response:
    """
    The players' statistics of every confirmed game of a published match. Many visitors share one
    computation across workers, invalidated immediately when scores, stats, or names change.
    """
    content = await get_scoreboard_json(tournament_id, match_id)
    if content is None:
        raise not_found(gettext_noop("Could not find match with id {id}"), match_id)
    return Response(content=content, media_type="application/json")


@router.get("/tournaments/{tournament_id}/player_stats", response_model=PlayerLeaderboardResponse)
async def get_player_stats(tournament_id: TournamentId, _: CachedReader) -> Response:
    """
    Every player's totals over the tournament's published games with statistics. Shared across
    workers like the scoreboards.
    """
    content = await get_leaderboard_json(tournament_id)
    return Response(content=content, media_type="application/json")
