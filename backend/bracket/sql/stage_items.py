from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from bracket import orm
from bracket.models.db.stage_item import StageItem, StageItemCreateBody, StageItemWithInputsCreate
from bracket.models.db.stage_item_inputs import StageItemInputCreateBodyEmpty
from bracket.models.db.stage_tree import StageItemWithRounds
from bracket.models.enums import ScoringMode
from bracket.sql.matches import sql_delete_matches_for_stage_item_id
from bracket.sql.rankings import get_default_rankings_in_tournament
from bracket.sql.stage_item_inputs import sql_create_stage_item_inputs, sql_delete_stage_item_inputs
from bracket.sql.stages import get_full_tournament_details
from bracket.utils.i18n import gettext
from bracket.utils.id_types import RankingId, StageItemId, TournamentId


async def _create_stage_item(
    session: AsyncSession, tournament_id: TournamentId, stage_item: StageItemCreateBody
) -> StageItem:
    entity = orm.StageItem(
        tournament_id=tournament_id,
        type=stage_item.type,
        stage_id=stage_item.stage_id,
        name=stage_item.get_name_or_default_name(),
        team_count=stage_item.team_count,
        best_of=stage_item.best_of,
        scoring_mode=stage_item.scoring_mode,
        ranking_id=stage_item.ranking_id
        if stage_item.ranking_id
        else (await get_default_rankings_in_tournament(session, tournament_id)).id,
    )
    session.add(entity)
    await session.flush()
    return StageItem.model_validate(entity)


async def sql_create_stage_item_with_inputs(
    session: AsyncSession, tournament_id: TournamentId, stage_item: StageItemWithInputsCreate
) -> StageItem:
    stage_item_result = await _create_stage_item(session, tournament_id, stage_item)
    await sql_create_stage_item_inputs(
        session, tournament_id, stage_item_result.id, stage_item.inputs
    )
    return stage_item_result


async def sql_create_stage_item_with_empty_inputs(
    session: AsyncSession, tournament_id: TournamentId, stage_item: StageItemCreateBody
) -> StageItem:
    result = await _create_stage_item(session, tournament_id, stage_item)
    await sql_create_stage_item_inputs(
        session,
        tournament_id,
        result.id,
        [StageItemInputCreateBodyEmpty(slot=i + 1) for i in range(stage_item.team_count)],
    )
    return result


async def sql_delete_stage_item(session: AsyncSession, stage_item_id: StageItemId) -> None:
    await sql_delete_matches_for_stage_item_id(session, stage_item_id)
    await sql_delete_stage_item_inputs(session, stage_item_id)
    await session.execute(delete(orm.StageItem).where(orm.StageItem.id == stage_item_id))


async def sql_update_stage_item(
    session: AsyncSession,
    stage_item_id: StageItemId,
    *,
    name: str,
    best_of: int,
    scoring_mode: ScoringMode,
) -> None:
    entity = await session.get(orm.StageItem, stage_item_id, populate_existing=True)
    if entity is not None:
        entity.name = name
        entity.best_of = best_of
        entity.scoring_mode = scoring_mode
        await session.flush()


async def get_stage_item_ids_by_ranking_id(
    session: AsyncSession, tournament_id: TournamentId, ranking_id: RankingId
) -> list[StageItemId]:
    ids = await session.scalars(
        select(orm.StageItem.id).where(
            orm.StageItem.ranking_id == ranking_id, orm.StageItem.tournament_id == tournament_id
        )
    )
    return [StageItemId(id_) for id_ in ids]


async def get_stage_item(
    session: AsyncSession, tournament_id: TournamentId, stage_item_id: StageItemId
) -> StageItemWithRounds:
    stages = await get_full_tournament_details(
        session, tournament_id, stage_item_ids={stage_item_id}
    )
    if len(stages) < 1 or len(stages[0].stage_items) < 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext("Stage item doesn't exist"),
        )
    return stages[0].stage_items[0]
