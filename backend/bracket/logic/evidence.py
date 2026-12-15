"""
Taking back what matches had with competitors they no longer have.

A match's result, its confirmed games, the config issued for it and its games' statistics all
belong to the teams that played or prepared it. When the match gets other competitors, as when a
knockout result is corrected or a stage is left again, they are discarded together: the history
keeps the result and the games, the config is retired and the statistics go with it, so that none
of them comes back if the old competitors return.
"""

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from bracket.logic.tournament_graph import TournamentGraph
from bracket.models.db.match import MatchWithSlots, is_played
from bracket.models.enums import ResultChange, RunRetirement
from bracket.sql.matchzy import MatchEvidence, retire_current_runs
from bracket.sql.results import (
    OfficialScore,
    ResultChangeEntry,
    advance_results_revision,
    sql_advance_match_revisions,
    sql_delete_games_for_matches,
    sql_record_result_changes,
    sql_reset_match_results,
)
from bracket.utils.id_types import TournamentId


def has_records(match: MatchWithSlots, evidence: MatchEvidence) -> bool:
    """
    Whether the match has anything of the teams that play it: a result, confirmed games, an issued
    config or statistics of its games.
    """
    return (
        is_played(match)
        or bool(match.games)
        or evidence.run_id is not None
        or bool(evidence.stats_games)
    )


def voided_entries(match: MatchWithSlots) -> list[ResultChangeEntry]:
    """The history of discarding a match's result and games."""
    entries = [ResultChangeEntry.game_voided(match.id, game) for game in match.games]
    if is_played(match):
        entries.append(
            ResultChangeEntry(
                match_id=match.id,
                change=ResultChange.RESULT_VOIDED,
                before=OfficialScore(match.stage_item_input1_score, match.stage_item_input2_score),
                after=None,
            )
        )
    return entries


async def discard_match_evidence(
    session: AsyncSession,
    tournament_id: TournamentId,
    graph: TournamentGraph,
    matches: Sequence[MatchWithSlots],
) -> None:
    """
    Discard the results, games, configs and statistics of these matches, in the database and in
    the graph. Their revisions advance, so that edits made before can't apply to them unseen.
    """
    if not matches:
        return
    await sql_record_result_changes(
        session, tournament_id, [entry for match in matches for entry in voided_entries(match)]
    )
    matches_with_games = [match.id for match in matches if match.games]
    played_matches = [match.id for match in matches if is_played(match)]
    await sql_delete_games_for_matches(session, matches_with_games)
    await sql_reset_match_results(session, played_matches)
    await retire_current_runs(session, [match.id for match in matches], RunRetirement.INVALIDATED)
    revisions = await sql_advance_match_revisions(session, [match.id for match in matches])
    await advance_results_revision(session, tournament_id)
    for match in matches:
        graph.update_match(
            match.id,
            stage_item_input1_score=0,
            stage_item_input2_score=0,
            scoreless_result=False,
            games=[],
            revision=revisions[match.id],
        )
