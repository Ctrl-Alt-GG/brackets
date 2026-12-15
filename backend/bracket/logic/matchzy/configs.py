"""
Configs that MatchZy servers load to run a match: checking a match is ready for one, issuing it,
and handing it to servers and organizers.

A config is issued once and never changes. It lists the teams in the order of the match's slots,
with the players of their lineups that have a SteamID, and the tournament's map pool and options.
Its run id is MatchZy's match id, under which the server records the match and names its statistics
files. A changed lineup or setting needs a new config with a new run id: MatchZy would reopen the
records of a run id it has seen.
"""

from typing import Any

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from bracket.config import config
from bracket.logic.matchzy.credentials import ServerCredentials, check_configured
from bracket.logic.matchzy.teams import matchzy_team_label
from bracket.logic.results import MatchContext
from bracket.models.db.match import Match, is_played
from bracket.models.db.matchzy import (
    SERVER_KEY_HEADER,
    MatchZyCommand,
    MatchZyMissingPlayer,
    MatchZyPlayer,
    MatchZyPreparation,
    MatchZyRun,
    MatchZyRunBody,
    MatchZyTeam,
    ReadinessCode,
    ReadinessIssue,
    RosterChange,
)
from bracket.models.db.stage_item_inputs import StageItemInputFinal
from bracket.models.db.tournament import Tournament
from bracket.models.enums import RunRetirement, ScoringMode, TournamentStatus
from bracket.models.problems import Problem, ProblemCode, problem_exception
from bracket.sql.matchzy import (
    IssuedPlayer,
    StoredRun,
    StoredSettings,
    allocate_run_id,
    get_current_run,
    get_issued_players,
    get_loadable_config,
    get_run,
    get_settings,
    retire_current_runs,
    sql_insert_run,
)
from bracket.sql.participation import get_team_roster
from bracket.sql.results import (
    get_actor,
    sql_advance_match_revisions,
    sql_set_series_lengths,
)
from bracket.sql.tournaments import sql_get_tournament
from bracket.utils.digests import json_digest
from bracket.utils.errors import forbidden
from bracket.utils.i18n import gettext, ngettext
from bracket.utils.id_types import MatchId, TournamentId
from bracket.utils.types import assert_some


def _issue(message: str, code: ReadinessCode) -> ReadinessIssue:
    return ReadinessIssue(code=code, message=message)


def _without_run_id(issued: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in issued.items() if key != "matchid"}


def _issued_players(teams: list[MatchZyTeam]) -> list[IssuedPlayer]:
    return [
        IssuedPlayer(
            steam_id64=int(player.steam_id64),
            slot=team.slot,
            player_id=player.player_id,
            name=player.name,
        )
        for team in teams
        for player in team.players
    ]


def build_config(
    run_id: int | None, teams: list[MatchZyTeam], settings: StoredSettings, best_of: int
) -> dict[str, Any]:
    """The config MatchZy loads, in its format. Without a run id, as the preview shows it."""
    issued: dict[str, Any] = {} if run_id is None else {"matchid": run_id}
    for team in teams:
        issued[f"team{team.slot}"] = {
            "id": str(team.team_id),
            "name": team.name,
            "players": {player.steam_id64: player.name for player in team.players},
        }
    return issued | {
        "num_maps": best_of,
        "maplist": settings.map_pool,
        "players_per_team": settings.players_per_team,
        # MatchZy waits for this many ready players on each side before it starts.
        "min_players_to_ready": settings.players_per_team,
        "wingman": settings.wingman,
        "veto_first": settings.veto_first.value,
        "side_type": settings.side_type.value,
        "clinch_series": True,
    }


def _digest(issued: dict[str, Any], players: list[IssuedPlayer]) -> str:
    return json_digest(
        {
            "config": issued,
            "players": sorted(
                [player.steam_id64, player.slot, player.player_id, player.name]
                for player in players
            ),
        }
    )


async def _teams(
    session: AsyncSession, tournament_id: TournamentId, context: MatchContext
) -> list[MatchZyTeam]:
    teams = []
    for slot, input_ in enumerate(
        (context.match.stage_item_input1, context.match.stage_item_input2), start=1
    ):
        if not isinstance(input_, StageItemInputFinal):
            continue
        roster = await get_team_roster(session, tournament_id, input_.team_id)
        teams.append(
            MatchZyTeam(
                slot=slot,
                team_id=input_.team_id,
                name=input_.team.name,
                label=matchzy_team_label(input_.team.name),
                players=[
                    MatchZyPlayer(
                        player_id=player.player_id,
                        name=player.name,
                        steam_id64=str(player.steam_id64),
                    )
                    for player in roster.lineup
                    if player.steam_id64 is not None
                ],
                missing_steam_ids=[
                    player.name for player in roster.lineup if player.steam_id64 is None
                ],
                missing_steam_id_players=[
                    MatchZyMissingPlayer(player_id=player.player_id, name=player.name)
                    for player in roster.lineup
                    if player.steam_id64 is None
                ],
                reserves=[player.name for player in roster.reserves],
            )
        )
    return teams


def _problems(
    context: MatchContext, settings: StoredSettings, teams: list[MatchZyTeam]
) -> list[ReadinessIssue]:
    problems = []
    if not settings.enabled:
        problems.append(
            _issue(
                gettext("Enable MatchZy in the tournament's settings first."),
                ReadinessCode.NOT_ENABLED,
            )
        )
    if context.stage_item.scoring_mode is not ScoringMode.PER_GAME:
        problems.append(
            _issue(
                gettext("MatchZy needs a stage item scored per game."),
                ReadinessCode.NOT_SCORED_PER_GAME,
            )
        )
    if context.round_.is_draft:
        problems.append(_issue(gettext("Publish the round first."), ReadinessCode.DRAFT_ROUND))
    if len(teams) < 2:
        problems.append(
            _issue(
                gettext("Both teams of the match have to be known."), ReadinessCode.TEAMS_UNKNOWN
            )
        )
    if is_played(context.match) or context.match.games:
        problems.append(
            _issue(
                gettext("The match has a result or confirmed games already. Correct them instead."),
                ReadinessCode.ALREADY_PLAYED,
            )
        )
    if not settings.map_pool:
        problems.append(
            _issue(
                gettext("Choose the maps of the pool in the tournament's settings."),
                ReadinessCode.EMPTY_MAP_POOL,
            )
        )
    elif len(settings.map_pool) < context.series_length:
        problems.append(
            _issue(
                gettext(
                    "A best of {best_of} needs at least {best_of} maps in the pool, which "
                    "has {count}.",
                    best_of=context.series_length,
                    count=len(settings.map_pool),
                ),
                ReadinessCode.MAP_POOL_TOO_SMALL,
            )
        )
    for team in teams:
        if len(team.players) < settings.players_per_team:
            problems.append(
                _issue(
                    ngettext(
                        "{team} has {count} player with a SteamID, and needs {needed}.",
                        "{team} has {count} players with a SteamID, and needs {needed}.",
                        len(team.players),
                        team=team.name,
                        needed=settings.players_per_team,
                    ),
                    ReadinessCode.TOO_FEW_PLAYERS,
                )
            )
    steam_ids = [player.steam_id64 for team in teams for player in team.players]
    if len(set(steam_ids)) < len(steam_ids):
        problems.append(
            _issue(gettext("A player is listed for both teams."), ReadinessCode.DUPLICATE_PLAYER)
        )
    for team in teams:
        if not team.label.strip():
            problems.append(
                _issue(
                    gettext(
                        'MatchZy keeps only letters, digits, spaces, "_" and "-" of team names, '
                        "which leaves nothing of {team}. Rename the team.",
                        team=team.name,
                    ),
                    ReadinessCode.TEAM_NAME_EMPTY,
                )
            )
    if len(teams) == 2 and teams[0].label.strip() and teams[0].label == teams[1].label:
        problems.append(
            _issue(
                gettext(
                    'MatchZy keeps only letters, digits, spaces, "_" and "-" of team names, '
                    "which makes {team1} and {team2} the same: {label}. Rename one of them.",
                    label=teams[0].label,
                    team1=teams[0].name,
                    team2=teams[1].name,
                ),
                ReadinessCode.TEAM_NAMES_IDENTICAL,
            )
        )
    return problems


def _notices(
    context: MatchContext, settings: StoredSettings, teams: list[MatchZyTeam]
) -> list[ReadinessIssue]:
    notices = []
    if len(settings.map_pool) == context.series_length:
        notices.append(
            _issue(
                gettext(
                    "The pool has as many maps as the series, so there is no veto: the maps are "
                    "played in the pool's order."
                ),
                ReadinessCode.MAPS_IN_ORDER,
            )
        )
    for team in teams:
        if team.missing_steam_ids:
            notices.append(
                _issue(
                    gettext(
                        "Players of {team} without a SteamID can't join the server: {players}.",
                        team=team.name,
                        players=", ".join(team.missing_steam_ids),
                    ),
                    ReadinessCode.MISSING_STEAM_IDS,
                )
            )
    return notices


async def describe_run(
    session: AsyncSession,
    run: StoredRun,
    context: MatchContext | None,
    teams: list[MatchZyTeam] | None = None,
) -> MatchZyRun:
    """
    The run as organizers see it. With the match's current `teams`, the players it lists
    differently from them.
    """
    issued = await get_issued_players(session, run.run_id)
    changes: list[RosterChange] = []
    if teams is not None:
        current = {
            (int(player.steam_id64), team.slot): player.name
            for team in teams
            for player in team.players
        }
        listed = {(player.steam_id64, player.slot): player.name for player in issued}
        changes = [
            RosterChange(name=name, slot=slot, in_config=True)
            for (steam_id, slot), name in listed.items()
            if (steam_id, slot) not in current
        ] + [
            RosterChange(name=name, slot=slot, in_config=False)
            for (steam_id, slot), name in current.items()
            if (steam_id, slot) not in listed
        ]
    return MatchZyRun(
        run_id=run.run_id,
        match_id=run.match_id,
        best_of=run.best_of,
        created=run.created,
        retired=run.retired,
        retirement=run.retirement,
        loadable=run.is_current
        and context is not None
        and not is_played(context.match)
        and not context.match.games,
        roster_changes=changes,
    )


async def prepare_match(
    session: AsyncSession, tournament_id: TournamentId, match: Match
) -> MatchZyPreparation:
    """What issuing a config for the match would give a server, and what keeps it from it."""
    context = await MatchContext.load(session, tournament_id, match.id)
    settings = await get_settings(session, tournament_id)
    teams = await _teams(session, tournament_id, context)
    problems = _problems(context, settings, teams)
    current = await get_current_run(session, match.id)
    return MatchZyPreparation(
        match_id=match.id,
        best_of=context.series_length,
        teams=teams,
        map_pool=settings.map_pool,
        problems=problems,
        notices=_notices(context, settings, teams),
        digest=(
            None
            if problems
            else _digest(
                build_config(None, teams, settings, context.series_length),
                _issued_players(teams),
            )
        ),
        current_run=(
            await describe_run(session, current, context, teams) if current is not None else None
        ),
    )


async def issue_run(
    session: AsyncSession, tournament: Tournament, match: Match, body: MatchZyRunBody
) -> MatchZyRun:
    """
    Issue the config that was reviewed. Issuing the same again returns the current one. Replacing
    the current one, which only an explicit request does, retires it with its games' statistics.
    """
    context = await MatchContext.load(session, tournament.id, match.id)
    settings = await get_settings(session, tournament.id)
    teams = await _teams(session, tournament.id, context)
    if problems := _problems(context, settings, teams):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, problems[0].message)
    preview = build_config(None, teams, settings, context.series_length)
    players = _issued_players(teams)
    digest = _digest(preview, players)
    if body.expected_digest != digest:
        raise problem_exception(
            status.HTTP_409_CONFLICT,
            Problem(
                code=ProblemCode.STALE_PREPARATION,
                message=gettext(
                    "The lineups or the MatchZy settings changed since this was reviewed. Review "
                    "the match again."
                ),
            ),
        )

    current = await get_current_run(session, match.id)
    if current is not None:
        if (
            _digest(
                _without_run_id(current.config), await get_issued_players(session, current.run_id)
            )
            == digest
        ):
            return await describe_run(session, current, context, teams)
        if not body.replace:
            raise problem_exception(
                status.HTTP_409_CONFLICT,
                Problem(
                    code=ProblemCode.CONFIG_ALREADY_ISSUED,
                    message=gettext(
                        "The match has a config already. Replace it to issue the new one: the "
                        "old one stops working."
                    ),
                ),
            )
        await retire_current_runs(session, [match.id], RunRetirement.REPLACED)

    run_id = await allocate_run_id(session)
    await sql_insert_run(
        session,
        run_id=run_id,
        tournament_id=tournament.id,
        match_id=match.id,
        best_of=context.series_length,
        config=build_config(run_id, teams, settings, context.series_length),
        players=players,
        created_by=get_actor(session),
    )
    if context.match.frozen_best_of is None:
        await sql_set_series_lengths(
            session,
            match.id,
            best_of=context.match.best_of,
            frozen_best_of=context.series_length,
        )
        await sql_advance_match_revisions(session, [match.id])
    issued = await get_current_run(session, match.id)
    assert issued is not None
    return await describe_run(session, issued, context, teams)


async def get_match_run(
    session: AsyncSession, tournament_id: TournamentId, match_id: MatchId, run_id: int
) -> StoredRun:
    """A run of the match, also a retired one: organizers can look at what was issued."""
    run = await get_run(session, tournament_id, run_id)
    if run is None or run.match_id != match_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, gettext("This match has no config with that id")
        )
    return run


def server_base_url() -> str:
    return (config.matchzy_base_url or config.base_url).rstrip("/") + config.api_prefix


def config_url(tournament_id: TournamentId, run_id: int) -> str:
    return f"{server_base_url()}/matchzy/tournaments/{tournament_id}/runs/{run_id}/config"


async def get_run_command(
    session: AsyncSession, tournament_id: TournamentId, match_id: MatchId, run_id: int
) -> MatchZyCommand:
    """The console command that loads the match's current config, with its read token."""
    run = await get_match_run(session, tournament_id, match_id, run_id)
    settings = await get_settings(session, tournament_id)
    if not run.is_current or not settings.enabled:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            gettext("Only the current config of a tournament with MatchZy enabled can be loaded"),
        )
    check_configured()
    url = config_url(tournament_id, run_id)
    token = assert_some(ServerCredentials.of(settings)).config_token(run_id)
    return MatchZyCommand(
        command=f'matchzy_loadmatch_url "{url}" "{SERVER_KEY_HEADER}" "{token}"',
        url=url,
        token=token,
    )


async def _is_open(session: AsyncSession, tournament_id: TournamentId) -> bool:
    return (await sql_get_tournament(session, tournament_id)).status is TournamentStatus.OPEN


async def accepts_upload_key(session: AsyncSession, tournament_id: TournamentId, key: str) -> bool:
    """Whether `key` is the upload key of an open tournament that has MatchZy enabled."""
    server = ServerCredentials.of(await get_settings(session, tournament_id))
    return (
        server is not None
        and server.accepts_upload_key(key)
        and await _is_open(session, tournament_id)
    )


def refused_to_server() -> HTTPException:
    """The same answer for every refusal, so that a server can't tell what exists."""
    return forbidden(gettext("This key can't do that"))


async def load_config_for_server(
    session: AsyncSession, tournament_id: TournamentId, run_id: int, key: str | None
) -> dict[str, Any]:
    """
    The issued config, for a server with its read token. Only while the run is the match's current
    one and nothing of it has been confirmed: after that, loading it again would restart a match
    that is already being recorded.
    """
    server = ServerCredentials.of(await get_settings(session, tournament_id))
    if key is None or server is None or not server.accepts_config_token(run_id, key):
        raise refused_to_server()
    issued = await get_loadable_config(session, tournament_id, run_id)
    if issued is None:
        raise refused_to_server()
    return issued
