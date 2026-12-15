"""The rounds of Swiss stage items, which are drawn, published and deleted one at a time."""

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status
from starlette.concurrency import run_in_threadpool

from bracket import orm
from bracket.logic.evidence import discard_match_evidence, has_records
from bracket.logic.limits import Limit, check_limit
from bracket.logic.planning.matches import schedule_all_matches
from bracket.logic.ranking.calculation import recalculate_ranking_for_stage_item
from bracket.logic.scheduling.swiss import SwissPairing, get_swiss_pairing
from bracket.logic.tournament_graph import TournamentGraph
from bracket.models.db.match import MatchCreateBody, SwissPairSwapBody
from bracket.models.db.round import Round, RoundCreateBody, RoundUpdateBody
from bracket.models.db.stage_tree import RoundWithMatches, StageItemWithRounds
from bracket.models.db.tournament import Tournament
from bracket.models.db.user import UserPublic
from bracket.sql.matches import (
    sql_create_matches,
    sql_delete_matches,
    sql_set_input_ids_for_matches,
)
from bracket.sql.matchzy import get_match_evidence
from bracket.sql.results import advance_results_revision
from bracket.sql.rounds import (
    get_next_round_name,
    sql_create_rounds,
    sql_delete_round,
    sql_update_round,
)
from bracket.sql.stage_items import get_stage_item
from bracket.sql.stages import get_full_tournament_details
from bracket.sql.tournaments import count_tournament_records
from bracket.sql.validation import validate_round_create
from bracket.utils.i18n import gettext, round_label
from bracket.utils.id_types import RoundId, TournamentId


def get_draft_round(stage_item: StageItemWithRounds) -> RoundWithMatches | None:
    return next(
        (round_ for round_ in sorted(stage_item.rounds, key=lambda r: r.id) if round_.is_draft),
        None,
    )


async def write_swiss_pairings(
    session: AsyncSession, tournament: Tournament, round_id: RoundId, pairing: SwissPairing
) -> None:
    await sql_create_matches(
        session,
        tournament.id,
        [
            MatchCreateBody(
                round_id=round_id,
                stage_item_input1_id=input1.id,
                stage_item_input2_id=input2.id,
                duration_minutes=tournament.duration_minutes,
                margin_minutes=tournament.margin_minutes,
            )
            for input1, input2 in pairing.pairs
        ],
    )


async def create_swiss_round(
    session: AsyncSession, tournament: Tournament, body: RoundCreateBody, user: UserPublic
) -> None:
    """
    Create the next round of a Swiss stage item as a draft in which every active team is paired.
    """
    del user
    await validate_round_create(session, tournament.id, body)
    check_limit(Limit.ROUNDS, await count_tournament_records(session, orm.Round, tournament.id))

    stage_item = await get_stage_item(session, tournament.id, stage_item_id=body.stage_item_id)
    if not stage_item.type.supports_dynamic_number_of_rounds:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "Rounds of {format} stage items are created automatically",
                format=stage_item.type.translated_label.lower(),
            ),
        )

    if (draft_round := get_draft_round(stage_item)) is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "Publish or discard the draft {round} first", round=round_label(draft_round.name)
            ),
        )

    # The pairing search is the heaviest computation of the app. In a worker thread, other
    # requests are still answered while it runs.
    pairing = await run_in_threadpool(get_swiss_pairing, stage_item)
    if len(pairing.pairs) < 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                gettext("Assign at least two active teams to this stage item first")
                if len(pairing.unpaired) < 2
                else gettext("Every team has already played every other team")
            ),
        )

    name = body.name or await get_next_round_name(session, tournament.id, stage_item.id)
    [round_id] = await sql_create_rounds(
        session, tournament.id, stage_item.id, [name], is_draft=True
    )
    await write_swiss_pairings(session, tournament, round_id, pairing)
    await schedule_all_matches(session, tournament.id, tournament=tournament)


async def regenerate_swiss_round(
    session: AsyncSession, tournament: Tournament, round_: RoundWithMatches
) -> None:
    """Replace the pairings of a Swiss draft, keeping the draft if no replacement is possible."""
    stage_item = await get_stage_item(session, tournament.id, round_.stage_item_id)
    if not round_.is_draft or not stage_item.type.supports_dynamic_number_of_rounds:
        raise HTTPException(400, gettext("Only a draft Swiss round can be regenerated"))
    evidence = await get_match_evidence(session, tournament.id)
    if any(has_records(match, evidence[match.id]) for match in round_.matches):
        raise HTTPException(
            400, gettext("Clear the draft's results and games before regenerating its pairings")
        )

    previous_rounds = stage_item.model_copy(
        update={
            "rounds": [candidate for candidate in stage_item.rounds if candidate.id != round_.id]
        }
    )
    pairing = await run_in_threadpool(get_swiss_pairing, previous_rounds)
    if not pairing.pairs:
        raise HTTPException(
            400, gettext("No replacement pairings are available. The draft was kept.")
        )

    await sql_delete_matches(session, [match.id for match in round_.matches])
    await write_swiss_pairings(session, tournament, round_.id, pairing)
    # Draft rounds don't count towards the standings, so the loaded stage item ranks the same.
    await recalculate_ranking_for_stage_item(session, tournament.id, stage_item)
    await schedule_all_matches(session, tournament.id, tournament=tournament)


async def delete_swiss_round(
    session: AsyncSession, tournament: Tournament, round_: RoundWithMatches
) -> None:
    stage_item = await get_stage_item(session, tournament.id, round_.stage_item_id)
    if not stage_item.type.supports_dynamic_number_of_rounds:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "The rounds of a {format} belong to its format and can't be deleted",
                format=stage_item.type.translated_label.lower(),
            ),
        )

    graph = TournamentGraph(await get_full_tournament_details(session, tournament.id))
    await discard_match_evidence(
        session, tournament.id, graph, graph.locate_round(round_.id)[1].matches
    )
    await sql_delete_matches(session, [match.id for match in round_.matches])
    await sql_delete_round(session, round_.id)

    remaining = stage_item.model_copy(
        update={
            "rounds": [candidate for candidate in stage_item.rounds if candidate.id != round_.id]
        }
    )
    await recalculate_ranking_for_stage_item(session, tournament.id, remaining)
    await schedule_all_matches(session, tournament.id, tournament=tournament)
    await advance_results_revision(session, tournament.id)


async def update_round(
    session: AsyncSession, tournament_id: TournamentId, round_: Round, body: RoundUpdateBody
) -> None:
    """
    Rename a round, or publish or withdraw a draft. Only Swiss rounds can be drafts: the rounds of
    the other formats are published with their stage item, and a withdrawn one couldn't be
    published again.
    """
    publication_changes = body.is_draft != round_.is_draft
    stage_item = await get_stage_item(session, tournament_id, round_.stage_item_id)
    if publication_changes and not stage_item.type.supports_dynamic_number_of_rounds:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "The rounds of a {format} are always published. Only Swiss rounds can be drafts.",
                format=stage_item.type.translated_label.lower(),
            ),
        )

    await sql_update_round(session, tournament_id, round_.id, body)

    # Only published rounds count, so publishing a round or taking it back changes the standings,
    # and the statistics that visitors see.
    if publication_changes:
        for candidate in stage_item.rounds:
            if candidate.id == round_.id:
                candidate.is_draft = body.is_draft
        await recalculate_ranking_for_stage_item(session, tournament_id, stage_item)
        await advance_results_revision(session, tournament_id)


async def swap_swiss_round_teams(
    session: AsyncSession,
    tournament: Tournament,
    round_: RoundWithMatches,
    body: SwissPairSwapBody,
) -> None:
    """Atomically swap two team slots between matches of a draft Swiss round."""
    stage_item = await get_stage_item(session, tournament.id, round_.stage_item_id)
    if not round_.is_draft or not stage_item.type.supports_dynamic_number_of_rounds:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext("Teams can only be swapped in a draft Swiss round"),
        )

    matches_by_id = {match.id: match for match in round_.matches}
    match1 = matches_by_id.get(body.match1_id)
    match2 = matches_by_id.get(body.match2_id)
    if match1 is None or match2 is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=gettext("Both matches must belong to this round"),
        )
    if match1.id == match2.id and body.slot1 == body.slot2:
        return

    evidence = await get_match_evidence(session, tournament.id)
    if has_records(match1, evidence[match1.id]) or has_records(match2, evidence[match2.id]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "Clear these matches' results, games and server configs before swapping their teams"
            ),
        )

    slots1 = [match1.stage_item_input1_id, match1.stage_item_input2_id]
    if match1.id == match2.id:
        slots1[body.slot1 - 1], slots1[body.slot2 - 1] = (
            slots1[body.slot2 - 1],
            slots1[body.slot1 - 1],
        )
        updates = [(match1.id, slots1[0], slots1[1])]
    else:
        slots2 = [match2.stage_item_input1_id, match2.stage_item_input2_id]
        slots1[body.slot1 - 1], slots2[body.slot2 - 1] = (
            slots2[body.slot2 - 1],
            slots1[body.slot1 - 1],
        )
        updates = [
            (match1.id, slots1[0], slots1[1]),
            (match2.id, slots2[0], slots2[1]),
        ]

    await sql_set_input_ids_for_matches(session, updates)
    await schedule_all_matches(session, tournament.id, tournament=tournament)
