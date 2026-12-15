"""
Commands that change matches' official results: a match's score, the games of a series, an awarded
walkover and a match's series length.

They run under the tournament's lock (`bracket.routes.access`), so the state they check is the
state they change. Each compares the revision the organizer edited with the match's current one.
It then works out what the change takes back besides the result itself: games that stop counting,
later matches that get other competitors, with what they had, and teams that already took a place
of a later stage but would no longer qualify for it. The organizer has to agree to exactly those
consequences (`CorrectionImpact`): if anything changed in the meantime, they are asked again.
"""

import dataclasses
from dataclasses import dataclass, field
from typing import Self

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from bracket.logic.evidence import has_records
from bracket.logic.planning.matches import schedule_all_matches
from bracket.logic.ranking.calculation import (
    determine_team_ranking_for_stage_item,
    recalculate_ranking_for_stage_item,
)
from bracket.logic.ranking.elimination import (
    get_inputs_to_update_in_subsequent_elimination_rounds,
    update_inputs_in_subsequent_elimination_rounds,
)
from bracket.logic.series import tally_series, walkover_is_valid
from bracket.logic.tournament_graph import TournamentGraph
from bracket.models.db.match import (
    Match,
    MatchBody,
    MatchGame,
    MatchGameBody,
    MatchSeriesBody,
    MatchWithSlots,
    is_played,
)
from bracket.models.db.ranking import Ranking
from bracket.models.db.stage_item import check_knockout_series_length
from bracket.models.db.stage_item_inputs import StageItemInput, StageItemInputFinal
from bracket.models.db.stage_tree import RoundWithMatches, StageItemWithRounds
from bracket.models.db.tournament import Tournament
from bracket.models.enums import ResultChange, RunRetirement, ScoringMode, StageType
from bracket.models.problems import ProblemCode, problem_exception
from bracket.models.series import (
    CorrectionImpact,
    ImpactedGame,
    ImpactedMatch,
    ImpactProblem,
    MatchSeries,
    QualifierChange,
    SeriesLengthSource,
    StaleRevisionProblem,
)
from bracket.sql.matches import sql_set_match_timing
from bracket.sql.matchzy import (
    MatchEvidence,
    TournamentEvidence,
    drop_game_stats,
    get_match_evidence,
    retire_current_runs,
)
from bracket.sql.rankings import get_ranking
from bracket.sql.results import (
    OfficialScore,
    ResultChangeEntry,
    advance_results_revision,
    sql_advance_match_revisions,
    sql_delete_games,
    sql_record_result_changes,
    sql_save_game,
    sql_set_series_lengths,
    sql_store_result,
)
from bracket.sql.stages import get_full_tournament_details
from bracket.utils.digests import json_digest
from bracket.utils.i18n import gettext
from bracket.utils.id_types import MatchId, TournamentId
from bracket.utils.types import assert_some

MatchResult = tuple[int, int, bool]


def result_of(match: MatchWithSlots) -> MatchResult:
    return match.stage_item_input1_score, match.stage_item_input2_score, match.scoreless_result


def is_award(match: MatchWithSlots) -> bool:
    """A match scored per game whose result was awarded, as a walkover, instead of played."""
    return is_played(match) and not match.games


@dataclass
class MatchContext:
    """
    A match with the stage tree it is in, and what game servers have of the tournament. Commands
    change the match through the graph, which updates it in place.
    """

    graph: TournamentGraph
    stage_item: StageItemWithRounds
    round_: RoundWithMatches
    match: MatchWithSlots
    evidence: TournamentEvidence

    @classmethod
    async def load(
        cls, session: AsyncSession, tournament_id: TournamentId, match_id: MatchId
    ) -> Self:
        graph = TournamentGraph(await get_full_tournament_details(session, tournament_id))
        match = graph.match(match_id)
        stage_item, round_ = graph.locate_round(match.round_id)
        return cls(
            graph=graph,
            stage_item=stage_item,
            round_=round_,
            match=match,
            evidence=await get_match_evidence(session, tournament_id),
        )

    @property
    def own_evidence(self) -> MatchEvidence:
        return self.evidence[self.match.id]

    def set_stats_games(self, stats_games: frozenset[int]) -> None:
        """The match's games with statistics, after a change to them."""
        self.evidence[self.match.id] = dataclasses.replace(
            self.own_evidence, stats_games=stats_games
        )

    @property
    def series_length(self) -> int:
        return self.match.series_length(self.stage_item.best_of)

    @property
    def is_knockout(self) -> bool:
        return self.stage_item.type is StageType.SINGLE_ELIMINATION

    def game(self, game_number: int) -> MatchGame | None:
        """The confirmed game with this number."""
        return next((game for game in self.match.games if game.game_number == game_number), None)

    def has_confirmed(self, game_number: int, score: OfficialScore) -> bool:
        """Whether the game is confirmed with exactly this score and map already."""
        game = self.game(game_number)
        return game is not None and OfficialScore.of(game) == score

    def series(self) -> MatchSeries:
        match = self.match
        tally = tally_series(self.series_length, match.games)
        return MatchSeries(
            match_id=match.id,
            revision=match.revision,
            best_of=self.series_length,
            best_of_source=(
                SeriesLengthSource.FROZEN
                if match.frozen_best_of is not None
                else SeriesLengthSource.MATCH
                if match.best_of is not None
                else SeriesLengthSource.STAGE_ITEM
            ),
            best_of_locked=match.frozen_best_of is not None
            and has_records(match, self.own_evidence),
            games=match.games,
            wins1=tally.wins1,
            wins2=tally.wins2,
            decided=tally.decided,
            stage_item_input1_score=match.stage_item_input1_score,
            stage_item_input2_score=match.stage_item_input2_score,
            scoreless_result=match.scoreless_result,
        )

    def check_revision(self, expected_revision: int) -> None:
        """The edit was made from the match as it is now."""
        if self.match.revision != expected_revision:
            raise problem_exception(
                status.HTTP_409_CONFLICT,
                StaleRevisionProblem(
                    code=ProblemCode.STALE_REVISION,
                    message=gettext(
                        "This match was changed in the meantime. Review its current state, then "
                        "save again."
                    ),
                    revision=self.match.revision,
                ),
            )

    def check_scored_per_game(self) -> None:
        if self.stage_item.scoring_mode is not ScoringMode.PER_GAME:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=gettext(
                    "This stage item's matches get their score directly. Switch it to scoring "
                    "per game to enter games."
                ),
            )


def check_competitors_known(match: MatchWithSlots) -> None:
    if not all(
        isinstance(input_, StageItemInputFinal)
        for input_ in (match.stage_item_input1, match.stage_item_input2)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext("A match can only get a result once both of its teams are known"),
        )


@dataclass
class ResultPlan:
    """What a change sets a match's games and result to, and the history it leaves."""

    # The games that count afterwards, in order.
    games: list[MatchGame]
    result: MatchResult
    entries: list[ResultChangeEntry]
    # Stored games that stop counting.
    voided: list[MatchGame] = field(default_factory=list)
    # A stored game the organizer takes back. Its statistics stay, to count again with its score.
    retracted: MatchGame | None = None
    # The games whose statistics go: they stop counting, or won't be played.
    dropped_stats: frozenset[int] = frozenset()
    # Whether the match's config is retired, with the statistics of all its games, as an awarded
    # result makes it pointless.
    retire_run: bool = False
    # Whether the series length is kept from now on.
    freeze: bool = False


def plan_games(
    context: MatchContext, games: list[MatchGame], entries: list[ResultChangeEntry]
) -> ResultPlan:
    """
    The plan for a series whose confirmed games become `games`: those after the game that decides
    it stop counting, and the statistics of every game after it go.
    """
    tally = tally_series(context.series_length, games)
    counted, voided = games[: tally.games_counted], games[tally.games_counted :]
    dropped_stats = frozenset(
        number
        for number in context.own_evidence.stats_games
        if tally.decided and number > tally.games_counted
    )
    return ResultPlan(
        games=counted,
        result=tally.result,
        entries=[
            *entries,
            *(ResultChangeEntry.game_voided(context.match.id, game) for game in voided),
        ],
        voided=voided,
        dropped_stats=dropped_stats,
        freeze=True,
    )


def team_name(input_: StageItemInput | None) -> str | None:
    return input_.team.name if isinstance(input_, StageItemInputFinal) else None


def simulate(context: MatchContext, plan: ResultPlan) -> StageItemWithRounds:
    """The match's stage item as the plan would leave it."""
    # Ranking reads its inputs, and knockout propagation builds replacements with with_slots.
    # Only the path to the edited match needs a private copy for the preview.
    edited = context.match.model_copy(
        update={
            "stage_item_input1_score": plan.result[0],
            "stage_item_input2_score": plan.result[1],
            "scoreless_result": plan.result[2],
            "games": plan.games,
        }
    )
    matches = [edited if match.id == edited.id else match for match in context.round_.matches]
    updated = context.round_.model_copy(update={"matches": matches})
    rounds = [
        updated if round_.id == updated.id else round_ for round_ in context.stage_item.rounds
    ]
    return context.stage_item.model_copy(update={"rounds": rounds})


def later_match_impacts(
    context: MatchContext, simulated: StageItemWithRounds
) -> list[ImpactedMatch]:
    """
    The later matches of a knockout bracket that get other competitors, where that takes away a
    team that was known, or a result, games, a config or statistics they had.
    """
    impacts = []
    updates = get_inputs_to_update_in_subsequent_elimination_rounds(
        context.round_.id, simulated, {context.match.id}
    )
    for match_id, updated in updates.items():
        before = context.graph.match(match_id)
        evidence = context.evidence[match_id]
        replaces_team = any(
            isinstance(old, StageItemInputFinal) and (new is None or new.id != old.id)
            for old, new in (
                (before.stage_item_input1, updated.stage_item_input1),
                (before.stage_item_input2, updated.stage_item_input2),
            )
        )
        if not (replaces_team or has_records(before, evidence)):
            continue
        impacts.append(
            ImpactedMatch(
                match_id=match_id,
                revision=before.revision,
                teams_before=[
                    team_name(before.stage_item_input1),
                    team_name(before.stage_item_input2),
                ],
                teams_after=[
                    team_name(updated.stage_item_input1),
                    team_name(updated.stage_item_input2),
                ],
                played=is_played(before),
                stage_item_input1_score=before.stage_item_input1_score,
                stage_item_input2_score=before.stage_item_input2_score,
                games=len(before.games),
                run_id=evidence.run_id,
                statistics=len(evidence.stats_games),
            )
        )
    return impacts


def assigned_places(context: MatchContext) -> list[tuple[StageItemWithRounds, StageItemInputFinal]]:
    return [
        (stage_item, slot)
        for stage_item in context.graph.stage_items()
        for slot in stage_item.inputs
        if isinstance(slot, StageItemInputFinal)
        and slot.winner_from_stage_item_id == context.stage_item.id
        and slot.winner_position is not None
    ]


def qualifier_changes(
    context: MatchContext,
    simulated: StageItemWithRounds,
    ranking: Ranking,
    advanced: list[tuple[StageItemWithRounds, StageItemInputFinal]],
) -> list[QualifierChange]:
    """The already assigned places a correction would give to other teams."""
    teams = {
        input_.id: input_
        for input_ in context.stage_item.inputs
        if isinstance(input_, StageItemInputFinal)
    }
    before = determine_team_ranking_for_stage_item(context.stage_item, ranking)
    after = determine_team_ranking_for_stage_item(simulated, ranking)
    changes = []
    for stage_item, slot in advanced:
        position = assert_some(slot.winner_position)
        team_before = (
            teams.get(before[position - 1].stage_item_input_id) if position <= len(before) else None
        )
        team_after = (
            teams.get(after[position - 1].stage_item_input_id) if position <= len(after) else None
        )
        if team_before is not None and (
            team_after is None or team_before.team_id != team_after.team_id
        ):
            changes.append(
                QualifierChange(
                    stage_item_id=stage_item.id,
                    position=position,
                    team_before=team_before.team.name,
                    team_before_id=team_before.team_id,
                    team_after=team_after.team.name if team_after else None,
                    team_after_id=team_after.team_id if team_after else None,
                )
            )
    return sorted(changes, key=lambda change: (change.stage_item_id, change.position))


async def assess_impact(
    session: AsyncSession, tournament_id: TournamentId, context: MatchContext, plan: ResultPlan
) -> CorrectionImpact:
    """What the plan takes back besides the match's result and games."""
    own = context.own_evidence
    result_changes = plan.result != result_of(context.match)
    standings_change = result_changes or plan.games != context.match.games
    matches: list[ImpactedMatch] = []
    qualifiers: list[QualifierChange] = []
    if context.is_knockout:
        if result_changes:
            matches = later_match_impacts(context, simulate(context, plan))
    elif standings_change and (places := assigned_places(context)):
        ranking = assert_some(
            await get_ranking(session, tournament_id, context.stage_item.ranking_id)
        )
        qualifiers = qualifier_changes(context, simulate(context, plan), ranking, places)
    # Voided games tell whether they had statistics. This counts those of games without a score.
    dropped_stats = own.stats_games if plan.retire_run else plan.dropped_stats
    confirmed = {game.game_number for game in context.match.games}
    consequences = {
        "voided_games": [
            ImpactedGame.model_validate(game, from_attributes=True) for game in plan.voided
        ],
        "retired_run_id": own.run_id if plan.retire_run else None,
        "dropped_statistics": len(dropped_stats - confirmed),
        "matches": matches,
        "qualifiers": qualifiers,
    }
    # The organizer agrees to these consequences of the match as it is, and to no others.
    digest = json_digest([context.match.revision, consequences])
    return CorrectionImpact.model_validate({**consequences, "digest": digest})


def require_acknowledgment(
    impact: CorrectionImpact, acknowledged: str | None, revision: int
) -> None:
    if impact.has_consequences and acknowledged != impact.digest:
        raise problem_exception(
            status.HTTP_409_CONFLICT,
            ImpactProblem(
                code=ProblemCode.IMPACT_NOT_ACKNOWLEDGED,
                message=gettext(
                    "This change takes back more than this result. Review what it discards, "
                    "then confirm it."
                ),
                revision=revision,
                impact=impact,
            ),
        )


async def apply_plan(
    session: AsyncSession, tournament: Tournament, context: MatchContext, plan: ResultPlan
) -> bool:
    """Store the result, propagate it and report whether it requires a new schedule."""
    match = context.match
    previous_games = {game.game_number: game for game in match.games}
    removed_games = [game.game_number for game in plan.voided]
    if plan.retracted is not None:
        removed_games.append(plan.retracted.game_number)
    await drop_game_stats(session, match.id, plan.dropped_stats)
    await sql_delete_games(session, match.id, removed_games)
    for game in plan.games:
        previous = previous_games.get(game.game_number)
        score = OfficialScore.of(game)
        if previous is None or OfficialScore.of(previous) != score:
            await sql_save_game(session, tournament.id, match.id, game.game_number, score)
    if plan.retire_run:
        await retire_current_runs(session, [match.id], RunRetirement.INVALIDATED)
        context.evidence[match.id] = MatchEvidence()
    else:
        context.set_stats_games(context.own_evidence.stats_games - plan.dropped_stats)
    await sql_record_result_changes(session, tournament.id, plan.entries)

    result_changes = plan.result != result_of(match)
    frozen_best_of = (
        context.series_length
        if plan.freeze and match.frozen_best_of is None
        else match.frozen_best_of
    )
    score1, score2, scoreless_result = plan.result
    revision = await sql_store_result(
        session,
        match.id,
        score1,
        score2,
        scoreless_result=scoreless_result,
        frozen_best_of=frozen_best_of,
    )
    context.graph.update_match(
        match.id,
        stage_item_input1_score=score1,
        stage_item_input2_score=score2,
        scoreless_result=scoreless_result,
        games=[
            game.model_copy(
                update={"has_stats": game.game_number in context.own_evidence.stats_games}
            )
            for game in plan.games
        ],
        frozen_best_of=frozen_best_of,
        revision=revision,
    )

    propagate = context.is_knockout and result_changes
    if propagate:
        await update_inputs_in_subsequent_elimination_rounds(
            session, tournament.id, context.graph, context.stage_item, context.round_.id, {match.id}
        )
    await recalculate_ranking_for_stage_item(session, tournament.id, context.stage_item)
    await advance_results_revision(session, tournament.id)
    return propagate


async def carry_out(
    session: AsyncSession,
    tournament: Tournament,
    context: MatchContext,
    plan: ResultPlan | None,
    acknowledged_impact: str | None,
    timing: tuple[int | None, int | None] | None = None,
) -> None:
    reschedule = False
    if plan is not None:
        impact = await assess_impact(session, tournament.id, context, plan)
        require_acknowledgment(impact, acknowledged_impact, context.match.revision)
        reschedule = await apply_plan(session, tournament, context, plan)

    current = context.match
    if timing is not None and timing != (
        current.custom_duration_minutes,
        current.custom_margin_minutes,
    ):
        await sql_set_match_timing(session, current.id, *timing)
        context.graph.update_match(
            current.id, custom_duration_minutes=timing[0], custom_margin_minutes=timing[1]
        )
        reschedule = True
    if reschedule:
        await schedule_all_matches(
            session, tournament.id, graph=context.graph, tournament=tournament
        )


def plan_direct_result(context: MatchContext, body: MatchBody) -> ResultPlan:
    """A match's score as an organizer enters it, or an awarded walkover."""
    match = context.match
    result = (body.stage_item_input1_score, body.stage_item_input2_score, body.scoreless_result)
    before = OfficialScore(*result_of(match)[:2]) if is_played(match) else None
    after = OfficialScore(*result[:2]) if body.has_result else None
    if body.has_result:
        check_competitors_known(match)

    if context.stage_item.scoring_mode is ScoringMode.PER_GAME:
        if body.intent == "walkover":
            winner, loser = sorted(result[:2], reverse=True)
            if not walkover_is_valid(context.series_length, winner, loser):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=gettext(
                        "A walkover is a win in games: give the winner more games than the "
                        "loser, and at most {best_of}.",
                        best_of=context.series_length,
                    ),
                )
            entries = [
                ResultChangeEntry(
                    match_id=match.id,
                    change=ResultChange.WALKOVER_AWARDED,
                    before=before,
                    after=after,
                    reason=body.reason,
                ),
                *(ResultChangeEntry.game_voided(match.id, game) for game in match.games),
            ]
            return ResultPlan(
                games=[],
                result=result,
                entries=entries,
                voided=list(match.games),
                retire_run=True,
                freeze=True,
            )
        if not body.has_result and is_award(match):
            return ResultPlan(
                games=[],
                result=result,
                entries=[
                    ResultChangeEntry(
                        match_id=match.id,
                        change=ResultChange.RESULT_RETRACTED,
                        before=before,
                        after=None,
                        reason=body.reason,
                    )
                ],
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "This match takes its result from its games. Enter its games, or award a walkover."
            ),
        )

    if context.is_knockout and body.has_result and result[0] == result[1]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "A knockout match needs a winner. Enter the score after overtime or the tiebreak."
            ),
        )
    change = (
        ResultChange.RESULT_RETRACTED
        if not body.has_result
        else ResultChange.WALKOVER_AWARDED
        if body.intent == "walkover"
        else ResultChange.RESULT_RECORDED
    )
    return ResultPlan(
        games=list(match.games),
        result=result,
        entries=[
            ResultChangeEntry(
                match_id=match.id, change=change, before=before, after=after, reason=body.reason
            )
        ],
        freeze=body.has_result,
    )


async def record_match_result(
    session: AsyncSession, tournament: Tournament, match: Match, body: MatchBody
) -> None:
    """
    Save a match's result and custom timing, and everything that follows from them: the later
    matches of a knockout bracket, the schedule, and the standings.

    A match scored per game takes its result from its games, so here it can only be awarded as a
    walkover, or such an award taken back with 0-0. Its custom timing can always change: an edit
    with the stored score changes only that.
    """
    context = await MatchContext.load(session, tournament.id, match.id)
    current = context.match
    context.check_revision(body.expected_revision)

    result = (body.stage_item_input1_score, body.stage_item_input2_score, body.scoreless_result)
    await carry_out(
        session,
        tournament,
        context,
        plan_direct_result(context, body) if result != result_of(current) else None,
        body.acknowledged_impact,
        timing=None
        if body.score_only
        else (body.custom_duration_minutes, body.custom_margin_minutes),
    )


def plan_game(
    context: MatchContext, game_number: int, score: OfficialScore, reason: str | None
) -> ResultPlan:
    """Confirming the next game of a series, or correcting a confirmed one."""
    check_competitors_known(context.match)
    existing = context.game(game_number)
    check_game_fits(context, game_number, score, correction=existing is not None)
    game = MatchGame(
        game_number=game_number, score1=score.score1, score2=score.score2, map_name=score.map_name
    )
    games = sorted(
        [*(other for other in context.match.games if other.game_number != game_number), game],
        key=lambda other: other.game_number,
    )
    return plan_games(
        context,
        games,
        [
            ResultChangeEntry(
                match_id=context.match.id,
                change=ResultChange.GAME_SAVED,
                game_number=game_number,
                before=OfficialScore.of(existing) if existing is not None else None,
                after=score,
                reason=reason,
            )
        ],
    )


async def save_game(
    session: AsyncSession,
    tournament: Tournament,
    match: Match,
    game_number: int,
    body: MatchGameBody,
) -> MatchSeries:
    """
    Confirm the next game of a series, or correct a confirmed one. Sending a game exactly as it is
    stored changes nothing, whatever revision it was sent from.
    """
    context = await MatchContext.load(session, tournament.id, match.id)
    context.check_scored_per_game()
    score = OfficialScore(body.score1, body.score2, body.map_name)
    if context.has_confirmed(game_number, score):
        return context.series()
    context.check_revision(body.expected_revision)
    await carry_out(
        session,
        tournament,
        context,
        plan_game(context, game_number, score, body.reason),
        body.acknowledged_impact,
    )
    return context.series()


def check_game_fits(
    context: MatchContext, game_number: int, score: OfficialScore, *, correction: bool
) -> None:
    """A game is the next one of a series that goes on, or one that was confirmed."""
    match = context.match
    if is_award(match):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "This match was awarded as a walkover. Take the award back to enter its games."
            ),
        )
    if game_number > context.series_length:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "This match is a best of {best_of}, so it has no game {number}.",
                best_of=context.series_length,
                number=game_number,
            ),
        )
    if game_number > len(match.games) + 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "Games are confirmed in order. Enter game {number} first.",
                number=len(match.games) + 1,
            ),
        )
    tally = tally_series(context.series_length, match.games)
    if not correction and tally.decided:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "The series was decided after game {number}, so no further game counts.",
                number=tally.games_counted,
            ),
        )
    if context.is_knockout and score.score1 == score.score2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "A knockout game needs a winner. Enter the score after overtime or the tiebreak."
            ),
        )


async def retract_game(
    session: AsyncSession,
    tournament: Tournament,
    match: Match,
    game_number: int,
    *,
    expected_revision: int,
    acknowledged_impact: str | None,
    reason: str | None = None,
) -> MatchSeries:
    """Take back the last confirmed game of a series, with the result it decided."""
    context = await MatchContext.load(session, tournament.id, match.id)
    context.check_scored_per_game()
    current = context.match
    if not current.games:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext("This match has no confirmed games."),
        )
    retracted = current.games[-1]
    if retracted.game_number != game_number:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "Only the last confirmed game, game {number}, can be taken back.",
                number=retracted.game_number,
            ),
        )
    context.check_revision(expected_revision)
    plan = plan_games(
        context,
        current.games[:-1],
        [
            ResultChangeEntry(
                match_id=current.id,
                change=ResultChange.GAME_RETRACTED,
                game_number=game_number,
                before=OfficialScore.of(retracted),
                after=None,
                reason=reason,
            )
        ],
    )
    plan.retracted = retracted
    await carry_out(session, tournament, context, plan, acknowledged_impact)
    return context.series()


async def set_series_length(
    session: AsyncSession, tournament: Tournament, match: Match, body: MatchSeriesBody
) -> MatchSeries:
    """
    Give the match a series length of its own, or let it play its stage item's again. The length
    is kept once the match is being played. Once its result, games and config are retired, this
    releases it.
    """
    context = await MatchContext.load(session, tournament.id, match.id)
    current = context.match
    context.check_revision(body.expected_revision)
    if current.frozen_best_of is not None and has_records(current, context.own_evidence):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "This match is being played as a best of {best_of}, so its length stays. Take "
                "back its result and games, and retire its config, to change it.",
                best_of=current.frozen_best_of,
            ),
        )
    if body.best_of is not None:
        try:
            check_knockout_series_length(context.stage_item.type, body.best_of)
        except ValueError as error:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(error)) from error
    if (body.best_of, None) == (current.best_of, current.frozen_best_of):
        return context.series()

    await sql_set_series_lengths(session, current.id, best_of=body.best_of, frozen_best_of=None)
    revisions = await sql_advance_match_revisions(session, [current.id])
    context.graph.update_match(
        current.id, best_of=body.best_of, frozen_best_of=None, revision=revisions[current.id]
    )
    # A series takes as long as its games.
    await schedule_all_matches(session, tournament.id, graph=context.graph, tournament=tournament)
    return context.series()
