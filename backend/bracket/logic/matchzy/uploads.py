"""
Statistics files that game servers and organizers upload, and how they become games' statistics.

A file becomes the statistics of its game as soon as it arrives. It says nothing about the map's
score, so visitors see the statistics once an organizer confirms the game's score, and no longer
while it is taken back. Game servers send files for games whose score isn't confirmed yet: once it
is, only an organizer adds the game's statistics, with its score. So nothing a server sends is
shown before an organizer has confirmed the game it is of. A game has the statistics of one file
at most: the same file again changes nothing, and another one replaces them only when an organizer
sends it with the game's score on purpose. Statistics go with their config, and with their game
when it stops counting.

Rows are attributed by the players the config listed, not by today's rosters or by names: a player
the config didn't list keeps the team they played for, when its name tells that, and no player.
"""

from dataclasses import dataclass
from typing import Self

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from bracket.logic.matchzy.stats_file import StatsFile, StatsFileError, parse_stats_file
from bracket.logic.matchzy.teams import matchzy_team_label
from bracket.logic.results import MatchContext, carry_out, plan_game
from bracket.logic.series import tally_series
from bracket.models.db.match import Match
from bracket.models.db.matchzy import MatchZyConfirmBody, SavedStatistics, StatsFileProblem
from bracket.models.db.tournament import Tournament
from bracket.models.problems import Problem, ProblemCode, problem_exception
from bracket.models.series import MatchSeries
from bracket.sql.matchzy import (
    PlayerStatsRow,
    StoredRun,
    StoredStats,
    drop_game_stats,
    get_game_stats,
    get_issued_players,
    get_run,
    get_settings,
    sql_insert_game_stats,
)
from bracket.sql.results import (
    OfficialScore,
    advance_results_revision,
    sql_advance_match_revisions,
)
from bracket.utils.i18n import gettext
from bracket.utils.id_types import MatchId, TournamentId
from bracket.utils.types import assert_some


async def check_uploads_enabled(session: AsyncSession, tournament_id: TournamentId) -> None:
    """Turning MatchZy off pauses uploads, organizers' included. Scores can still be entered."""
    if not (await get_settings(session, tournament_id)).enabled:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            gettext("MatchZy is disabled for this tournament, so it takes no statistics files."),
        )


def read_stats_file(content: bytes) -> StatsFile:
    try:
        return parse_stats_file(content)
    except StatsFileError as error:
        raise problem_exception(
            status.HTTP_400_BAD_REQUEST,
            StatsFileProblem(
                code=ProblemCode.INVALID_STATS_FILE,
                message=error.message,
                row=error.row,
                column=error.column,
            ),
        ) from error


async def attribute_rows(
    session: AsyncSession, run: StoredRun, file: StatsFile
) -> list[PlayerStatsRow]:
    """
    Whom the rows are of. A player the config listed is theirs, in the slot they were listed for,
    unless the server put them in the other team. Another player gets the slot whose team name the
    row has, when exactly one has it, and no player.
    """
    issued = {player.steam_id64: player for player in await get_issued_players(session, run.run_id)}
    labels = {slot: matchzy_team_label(str(run.config[f"team{slot}"]["name"])) for slot in (1, 2)}
    rows = []
    for row in file.rows:
        named_slots = [slot for slot, label in labels.items() if label == row.team]
        listed = issued.get(row.steam_id64)
        if listed is not None:
            contradicted = len(named_slots) == 1 and named_slots[0] != listed.slot
            slot = None if contradicted else listed.slot
            player_id = listed.player_id
        else:
            slot = named_slots[0] if len(named_slots) == 1 else None
            player_id = None
        rows.append(
            PlayerStatsRow(
                steam_id64=row.steam_id64,
                name=row.name,
                team=row.team,
                slot=slot,
                player_id=player_id,
                counters=row.counters,
            )
        )
    return rows


async def run_of_file(
    session: AsyncSession, tournament_id: TournamentId, file: StatsFile
) -> StoredRun:
    """The config the file is of: its match's current one, which has a game for it."""
    run = await get_run(session, tournament_id, file.run_id)
    if run is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            gettext(
                "This file is of match {run_id}, for which this tournament issued no config.",
                run_id=file.run_id,
            ),
        )
    if not run.is_current:
        raise problem_exception(
            status.HTTP_409_CONFLICT,
            Problem(
                code=ProblemCode.RUN_RETIRED,
                message=gettext(
                    "This file is of config {run_id}, which was replaced or retired. Its games "
                    "don't count.",
                    run_id=run.run_id,
                ),
            ),
        )
    if file.game_number > run.best_of:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            gettext(
                "Config {run_id} is for a best of {best_of}, so it has no game {number}.",
                run_id=run.run_id,
                best_of=run.best_of,
                number=file.game_number,
            ),
        )
    return run


async def published_stats_changed(
    session: AsyncSession, tournament_id: TournamentId, context: MatchContext, game_number: int
) -> None:
    """The statistics of a confirmed game changed, which visitors see."""
    match_id = context.match.id
    has_stats = game_number in context.own_evidence.stats_games
    revisions = await sql_advance_match_revisions(session, [match_id])
    context.graph.update_match(
        match_id,
        revision=revisions[match_id],
        games=[
            game.model_copy(update={"has_stats": has_stats})
            if game.game_number == game_number
            else game
            for game in context.match.games
        ],
    )
    await advance_results_revision(session, tournament_id)


@dataclass(frozen=True, slots=True)
class StatsUpload:
    """A statistics file of a game of its match's current config, and the statistics it has now."""

    context: MatchContext
    run: StoredRun
    file: StatsFile
    stored: StoredStats | None

    @classmethod
    async def of(
        cls, session: AsyncSession, context: MatchContext, run: StoredRun, file: StatsFile
    ) -> Self:
        stored = await get_game_stats(session, context.match.id, file.game_number)
        return cls(context, run, file, stored)

    @property
    def is_repeat(self) -> bool:
        """Whether the game has the statistics of this very file already."""
        return self.stored is not None and self.stored.digest == self.file.digest

    def check_server_may_send(self) -> None:
        """A game server adds statistics only to a game whose score isn't confirmed yet."""
        if not self.is_repeat and self.context.game(self.file.game_number) is not None:
            raise problem_exception(
                status.HTTP_409_CONFLICT,
                Problem(
                    code=ProblemCode.GAME_CONFIRMED,
                    message=gettext(
                        "Game {number} is confirmed already, so only organizers add its "
                        "statistics: with the game's score.",
                        number=self.file.game_number,
                    ),
                ),
            )

    def check_replacement(self, *, replace: bool) -> None:
        """Another file takes the place of a game's statistics only on purpose (`replace`)."""
        if self.stored is not None and not self.is_repeat and not replace:
            raise problem_exception(
                status.HTTP_409_CONFLICT,
                Problem(
                    code=ProblemCode.STATS_CONFLICT,
                    message=gettext(
                        "Game {number} already has the statistics of another file. Organizers "
                        "can replace them with the game's score.",
                        number=self.file.game_number,
                    ),
                ),
            )

    async def save(self, session: AsyncSession, tournament_id: TournamentId) -> None:
        """Keep the file as the statistics of its game, once `check_replacement` allowed it."""
        if self.is_repeat:
            return
        context, number = self.context, self.file.game_number
        if self.stored is not None:
            await drop_game_stats(session, context.match.id, [number])
        await sql_insert_game_stats(
            session,
            tournament_id=tournament_id,
            match_id=context.match.id,
            game_number=number,
            run_id=self.run.run_id,
            digest=self.file.digest,
            rows=await attribute_rows(session, self.run, self.file),
        )
        context.set_stats_games(context.own_evidence.stats_games | {number})
        if context.game(number) is not None:
            await published_stats_changed(session, tournament_id, context, number)


async def receive_server_stats(
    session: AsyncSession, tournament_id: TournamentId, content: bytes
) -> SavedStatistics:
    """
    A statistics file from a game server, which becomes the statistics of its game. The file names
    its config and its map, so this needs nothing else.
    """
    file = read_stats_file(content)
    run = await run_of_file(session, tournament_id, file)
    match_id = assert_some(run.match_id)
    context = await MatchContext.load(session, tournament_id, match_id)
    tally = tally_series(context.series_length, context.match.games)
    if tally.decided and file.game_number > tally.games_counted:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            gettext(
                "The series was decided after game {number}, so game {game} doesn't count.",
                number=tally.games_counted,
                game=file.game_number,
            ),
        )
    upload = await StatsUpload.of(session, context, run, file)
    upload.check_server_may_send()
    upload.check_replacement(replace=False)
    await upload.save(session, tournament_id)
    return SavedStatistics(match_id=match_id, game_number=file.game_number)


async def confirm_game_with_stats(
    session: AsyncSession,
    tournament: Tournament,
    match: Match,
    game_number: int,
    body: MatchZyConfirmBody,
    content: bytes,
) -> MatchSeries:
    """
    Confirm a game's score with its statistics file: both are saved, or neither. A confirmed game
    keeps its score when it is sent unchanged, as when its file comes later. Sending the same
    again changes nothing.
    """
    await check_uploads_enabled(session, tournament.id)
    context = await MatchContext.load(session, tournament.id, match.id)
    context.check_scored_per_game()
    file = read_stats_file(content)
    run = await get_run(session, tournament.id, file.run_id)
    if (
        run is None
        or not run.is_current
        or run.match_id != context.match.id
        or file.game_number != game_number
    ):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            gettext(
                "This file is of game {number} of config {run_id}, not of game {game} of this "
                "match's current config.",
                number=file.game_number,
                run_id=file.run_id,
                game=game_number,
            ),
        )
    upload = await StatsUpload.of(session, context, run, file)
    score = OfficialScore(body.score1, body.score2, body.map_name)
    confirmed = context.has_confirmed(game_number, score)
    if confirmed and upload.is_repeat:
        return context.series()
    context.check_revision(body.expected_revision)
    # A conflict is reported before the consequences of the score are: the organizer decides on
    # the file first.
    upload.check_replacement(replace=body.replace)
    if not confirmed:
        await carry_out(
            session,
            tournament,
            context,
            plan_game(context, game_number, score, body.reason),
            body.acknowledged_impact,
        )
    await upload.save(session, tournament.id)
    return context.series()


async def remove_game_stats(
    session: AsyncSession,
    tournament: Tournament,
    match_id: MatchId,
    game_number: int,
    *,
    expected_revision: int,
) -> MatchSeries:
    """Drop the statistics of a game. Its score, and the series, stay as they are."""
    context = await MatchContext.load(session, tournament.id, match_id)
    context.check_revision(expected_revision)
    if game_number not in context.own_evidence.stats_games:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            gettext("Game {number} has no statistics.", number=game_number),
        )
    await drop_game_stats(session, match_id, [game_number])
    context.set_stats_games(context.own_evidence.stats_games - {game_number})
    if context.game(game_number) is not None:
        await published_stats_changed(session, tournament.id, context, game_number)
    return context.series()
