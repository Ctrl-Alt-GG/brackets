"""Stage items: the groups, brackets and Swiss stages within a stage, and their slots."""

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from bracket import orm
from bracket.logic.evidence import discard_match_evidence, has_records
from bracket.logic.planning.matches import schedule_all_matches
from bracket.logic.ranking.calculation import recalculate_ranking_for_stage_item
from bracket.logic.ranking.elimination import update_inputs_in_complete_elimination_stage_item
from bracket.logic.scheduling.builder import build_matches_for_stage_item, get_stage_format
from bracket.logic.subscriptions import Limit, check_requirement
from bracket.logic.tournament_graph import TournamentGraph
from bracket.models.db.stage_item import (
    StageItemCreateBody,
    StageItemUpdateBody,
    check_knockout_series_length,
)
from bracket.models.db.stage_item_inputs import (
    StageItemInputUpdateBody,
    StageItemInputUpdateBodyTentative,
)
from bracket.models.db.stage_tree import StageItemWithRounds
from bracket.models.db.user import UserPublic
from bracket.models.enums import StageType
from bracket.sql.matchzy import get_match_evidence
from bracket.sql.results import advance_results_revision
from bracket.sql.stage_item_inputs import get_stage_item_input_by_id, sql_update_stage_item_input
from bracket.sql.stage_items import (
    sql_create_stage_item_with_empty_inputs,
    sql_delete_stage_item,
    sql_update_stage_item,
)
from bracket.sql.stages import get_full_tournament_details
from bracket.sql.tournaments import count_tournament_records
from bracket.sql.validation import validate_stage_item_create, validate_stage_item_input_update
from bracket.utils.errors import (
    ForeignKey,
    UniqueIndex,
    check_foreign_key_violation,
    check_unique_constraint_violation,
)
from bracket.utils.i18n import gettext
from bracket.utils.id_types import StageItemId, StageItemInputId, TournamentId


async def create_stage_item(
    session: AsyncSession,
    tournament_id: TournamentId,
    body: StageItemCreateBody,
    user: UserPublic,
) -> None:
    """
    Create a stage item with the rounds and matches of its format. Those rounds count towards the
    tournament's limit, so a stage item that would exceed it isn't created at all.
    """
    await validate_stage_item_create(session, tournament_id, body)
    check_requirement(
        Limit.STAGE_ITEMS,
        await count_tournament_records(session, orm.StageItem, tournament_id),
        user,
    )
    check_requirement(
        Limit.ROUNDS,
        await count_tournament_records(session, orm.Round, tournament_id),
        user,
        additions=get_stage_format(body.type, body.team_count).rounds,
    )

    stage_item = await sql_create_stage_item_with_empty_inputs(session, tournament_id, body)
    await build_matches_for_stage_item(session, stage_item, tournament_id)
    await schedule_all_matches(session, tournament_id)


async def update_stage_item(
    session: AsyncSession,
    tournament_id: TournamentId,
    stage_item: StageItemWithRounds,
    body: StageItemUpdateBody,
) -> None:
    """
    Rename a stage item, or change the series its matches play and how they are scored.

    A new series length reaches the matches that play the stage item's, until play starts in them.
    The scoring stays once a match of the stage item has a result, games or a config, or had one:
    scores of the two kinds can't be ranked together.
    """
    best_of = body.best_of if body.best_of is not None else stage_item.best_of
    scoring_mode = body.scoring_mode if body.scoring_mode is not None else stage_item.scoring_mode
    try:
        check_knockout_series_length(stage_item.type, best_of)
    except ValueError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(error)) from error
    if scoring_mode is not stage_item.scoring_mode:
        evidence = await get_match_evidence(session, tournament_id)
        if any(
            match.frozen_best_of is not None or has_records(match, evidence[match.id])
            for round_ in stage_item.rounds
            for match in round_.matches
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=gettext(
                    "This stage item's matches have been played or prepared, so they keep how "
                    "they are scored. Score a new stage the other way."
                ),
            )

    await sql_update_stage_item(
        session, stage_item.id, name=body.name, best_of=best_of, scoring_mode=scoring_mode
    )
    if best_of == stage_item.best_of and scoring_mode is stage_item.scoring_mode:
        return
    graph = TournamentGraph(await get_full_tournament_details(session, tournament_id))
    updated = graph.stage_item(stage_item.id)
    await recalculate_ranking_for_stage_item(session, tournament_id, updated)
    if stage_item.type is StageType.SINGLE_ELIMINATION:
        await update_inputs_in_complete_elimination_stage_item(
            session, tournament_id, graph, updated
        )
    if best_of != stage_item.best_of:
        # A series takes as long as its games.
        await schedule_all_matches(session, tournament_id, graph=graph)


async def delete_stage_item(
    session: AsyncSession, tournament_id: TournamentId, stage_item_id: StageItemId
) -> None:
    """
    Delete a stage item with its rounds and matches.

    Slots of later stage items that take a team from it become open again. That is refused
    once such a stage item has results, which belong to the teams that advanced.
    """
    graph = TournamentGraph(await get_full_tournament_details(session, tournament_id))
    evidence = await get_match_evidence(session, tournament_id)
    fed_with_results = sorted(
        {
            stage_item.label
            for stage_item in graph.stage_items()
            if any(
                input_.winner_from_stage_item_id == stage_item_id for input_ in stage_item.inputs
            )
            and any(
                has_records(match, evidence[match.id])
                for round_ in stage_item.rounds
                for match in round_.matches
            )
        }
    )
    if fed_with_results:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "{items} takes teams from this stage item and already has results. Delete it "
                "first.",
                items=", ".join(fed_with_results),
            ),
        )

    deleted = graph.stage_item(stage_item_id)
    await discard_match_evidence(
        session,
        tournament_id,
        graph,
        [match for round_ in deleted.rounds for match in round_.matches],
    )
    await sql_delete_stage_item(session, stage_item_id)
    await schedule_all_matches(session, tournament_id)
    await advance_results_revision(session, tournament_id)


async def update_stage_item_input(
    session: AsyncSession,
    tournament_id: TournamentId,
    stage_item: StageItemWithRounds,
    stage_item_input_id: StageItemInputId,
    body: StageItemInputUpdateBody,
) -> None:
    """Change what fills a slot: a team, a place of an earlier stage item, or nothing."""
    stage_item_input = await get_stage_item_input_by_id(session, tournament_id, stage_item_input_id)
    await validate_stage_item_input_update(
        session, tournament_id, stage_item_input, body, stage_item
    )
    assert stage_item_input is not None
    if isinstance(body, StageItemInputUpdateBodyTentative):
        unchanged = (
            stage_item_input.winner_from_stage_item_id == body.winner_from_stage_item_id
            and stage_item_input.winner_position == body.winner_position
        )
    else:
        unchanged = (
            stage_item_input.team_id == body.team_id
            and stage_item_input.winner_from_stage_item_id is None
        )
    if unchanged:
        return
    evidence = await get_match_evidence(session, tournament_id)
    if any(
        has_records(match, evidence[match.id])
        and stage_item_input_id in (match.stage_item_input1_id, match.stage_item_input2_id)
        for round_ in stage_item.rounds
        for match in round_.matches
    ):
        raise HTTPException(
            400,
            gettext(
                "Clear this team's match results, games and server configs in Rounds before "
                "changing its slot. They must stay with the teams that played them."
            ),
        )

    with (
        check_unique_constraint_violation(
            {
                UniqueIndex.stage_item_inputs_stage_item_id_team_id_key,
                UniqueIndex.stage_item_inputs_stage_item_id_winner_from_stage_item_id_w_key,
            },
        ),
        check_foreign_key_violation({ForeignKey.stage_item_inputs_team_id_fkey}),
    ):
        await sql_update_stage_item_input(
            session, tournament_id, stage_item.id, stage_item_input_id, body
        )

    graph = TournamentGraph(await get_full_tournament_details(session, tournament_id))
    await recalculate_ranking_for_stage_item(
        session, tournament_id, graph.stage_item(stage_item.id)
    )
    # The slot's team may play elsewhere at the times its matches were planned for.
    await schedule_all_matches(session, tournament_id, graph=graph)
