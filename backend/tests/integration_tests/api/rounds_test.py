from http import HTTPMethod

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bracket import orm
from bracket.models.db.round import Round
from bracket.models.db.stage_item_inputs import StageItemInputInsertable
from bracket.models.enums import StageType
from bracket.sql.stage_items import get_stage_item
from tests.dummy_records import (
    DUMMY_ROUND1,
    DUMMY_STAGE1,
    DUMMY_STAGE_ITEM1,
    DUMMY_TEAM1,
    DUMMY_TEAM2,
)
from tests.integration_tests.api.shared import SUCCESS_RESPONSE, send_tournament_request
from tests.integration_tests.models import AuthContext
from tests.integration_tests.sql import (
    assert_row_count_and_clear,
    inserted_round,
    inserted_stage,
    inserted_stage_item,
    inserted_stage_item_input,
    inserted_team,
)


@pytest.mark.asyncio(loop_scope="session")
async def test_create_round(
    session: AsyncSession, startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with (
        inserted_team(DUMMY_TEAM1, auth_context.tournament.id) as team1_inserted,
        inserted_team(DUMMY_TEAM2, auth_context.tournament.id) as team2_inserted,
        inserted_stage(
            DUMMY_STAGE1.model_copy(update={"tournament_id": auth_context.tournament.id})
        ) as stage_inserted,
        inserted_stage_item(
            DUMMY_STAGE_ITEM1.model_copy(
                update={
                    "stage_id": stage_inserted.id,
                    "type": StageType.SWISS,
                    "ranking_id": auth_context.ranking.id,
                }
            )
        ) as stage_item_inserted,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=1,
                team_id=team1_inserted.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item_inserted.id,
            )
        ),
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=2,
                team_id=team2_inserted.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item_inserted.id,
            )
        ),
    ):
        assert (
            await send_tournament_request(
                HTTPMethod.POST,
                "rounds",
                auth_context,
                json={"stage_item_id": stage_item_inserted.id},
            )
            == SUCCESS_RESPONSE
        )
        stage_item = await get_stage_item(
            session, auth_context.tournament.id, stage_item_inserted.id
        )
        [round_] = stage_item.rounds
        assert round_.is_draft
        assert len(round_.matches) == 1

        await assert_row_count_and_clear(orm.Round, 1)


@pytest.mark.asyncio(loop_scope="session")
async def test_delete_round(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with (
        inserted_team(DUMMY_TEAM1, auth_context.tournament.id),
        inserted_stage(
            DUMMY_STAGE1.model_copy(update={"tournament_id": auth_context.tournament.id})
        ) as stage_inserted,
        inserted_stage_item(
            DUMMY_STAGE_ITEM1.model_copy(
                update={
                    "stage_id": stage_inserted.id,
                    "ranking_id": auth_context.ranking.id,
                    "type": StageType.SWISS,
                }
            )
        ) as stage_item_inserted,
        inserted_round(
            DUMMY_ROUND1.model_copy(update={"stage_item_id": stage_item_inserted.id})
        ) as round_inserted,
    ):
        assert (
            await send_tournament_request(
                HTTPMethod.DELETE, f"rounds/{round_inserted.id}", auth_context, {}
            )
            == SUCCESS_RESPONSE
        )
        await assert_row_count_and_clear(orm.Round, 0)


@pytest.mark.asyncio(loop_scope="session")
async def test_delete_round_of_fixed_format(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    """Only Swiss rounds are drawn one at a time. The rounds of the other formats stay."""
    async with (
        inserted_team(DUMMY_TEAM1, auth_context.tournament.id),
        inserted_stage(
            DUMMY_STAGE1.model_copy(update={"tournament_id": auth_context.tournament.id})
        ) as stage_inserted,
        inserted_stage_item(
            DUMMY_STAGE_ITEM1.model_copy(
                update={"stage_id": stage_inserted.id, "ranking_id": auth_context.ranking.id}
            )
        ) as stage_item_inserted,
        inserted_round(
            DUMMY_ROUND1.model_copy(update={"stage_item_id": stage_item_inserted.id})
        ) as round_inserted,
    ):
        responses = [
            await send_tournament_request(HTTPMethod.DELETE, f"rounds/{round_id}", auth_context, {})
            for round_id in (round_inserted.id, 999_999)
        ]

    assert responses == [
        {"detail": "The rounds of a round robin belong to its format and can't be deleted"},
        {"detail": "Could not find round with id 999999"},
    ]


@pytest.mark.asyncio(loop_scope="session")
async def test_update_round(
    session: AsyncSession, startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    """A Swiss round can be renamed and withdrawn into a draft."""
    body = {"name": "Some new name", "is_draft": True}
    async with (
        inserted_team(DUMMY_TEAM1, auth_context.tournament.id),
        inserted_stage(
            DUMMY_STAGE1.model_copy(update={"tournament_id": auth_context.tournament.id})
        ) as stage_inserted,
        inserted_stage_item(
            DUMMY_STAGE_ITEM1.model_copy(
                update={
                    "stage_id": stage_inserted.id,
                    "ranking_id": auth_context.ranking.id,
                    "type": StageType.SWISS,
                }
            )
        ) as stage_item_inserted,
        inserted_round(
            DUMMY_ROUND1.model_copy(update={"stage_item_id": stage_item_inserted.id})
        ) as round_inserted,
    ):
        assert (
            await send_tournament_request(
                HTTPMethod.PUT, f"rounds/{round_inserted.id}", auth_context, None, body
            )
            == SUCCESS_RESPONSE
        )
        updated_round = Round.model_validate(
            await session.scalar(
                (select(orm.Round).where(orm.Round.id == round_inserted.id)).execution_options(
                    populate_existing=True
                )
            )
        )
        assert updated_round.name == body["name"]
        assert updated_round.is_draft == body["is_draft"]

        await assert_row_count_and_clear(orm.Round, 1)


@pytest.mark.asyncio(loop_scope="session")
async def test_swap_swiss_draft_round_teams(
    session: AsyncSession, startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    """Draft Swiss pairings can swap two teams across matches atomically, while published cannot."""
    async with (
        inserted_team(DUMMY_TEAM1, auth_context.tournament.id) as team1,
        inserted_team(DUMMY_TEAM2, auth_context.tournament.id) as team2,
        inserted_team(
            DUMMY_TEAM1.model_copy(update={"name": "Team 3"}), auth_context.tournament.id
        ) as team3,
        inserted_team(
            DUMMY_TEAM2.model_copy(update={"name": "Team 4"}), auth_context.tournament.id
        ) as team4,
        inserted_stage(
            DUMMY_STAGE1.model_copy(update={"tournament_id": auth_context.tournament.id})
        ) as stage_inserted,
        inserted_stage_item(
            DUMMY_STAGE_ITEM1.model_copy(
                update={
                    "stage_id": stage_inserted.id,
                    "type": StageType.SWISS,
                    "ranking_id": auth_context.ranking.id,
                    "team_count": 4,
                }
            )
        ) as stage_item_inserted,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=1,
                team_id=team1.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item_inserted.id,
            )
        ),
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=2,
                team_id=team2.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item_inserted.id,
            )
        ),
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=3,
                team_id=team3.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item_inserted.id,
            )
        ),
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=4,
                team_id=team4.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item_inserted.id,
            )
        ),
    ):
        assert (
            await send_tournament_request(
                HTTPMethod.POST,
                "rounds",
                auth_context,
                json={"stage_item_id": stage_item_inserted.id},
            )
            == SUCCESS_RESPONSE
        )
        stage_item = await get_stage_item(
            session, auth_context.tournament.id, stage_item_inserted.id
        )
        [draft_round] = stage_item.rounds
        match1, match2 = sorted(draft_round.matches, key=lambda m: m.id)
        before_m1 = (match1.stage_item_input1_id, match1.stage_item_input2_id)
        before_m2 = (match2.stage_item_input1_id, match2.stage_item_input2_id)

        assert (
            await send_tournament_request(
                HTTPMethod.POST,
                f"rounds/{draft_round.id}/swap",
                auth_context,
                json={"match1_id": match1.id, "slot1": 2, "match2_id": match2.id, "slot2": 1},
            )
            == SUCCESS_RESPONSE
        )
        session.expire_all()
        reloaded = await get_stage_item(session, auth_context.tournament.id, stage_item_inserted.id)
        after_m1, after_m2 = sorted(reloaded.rounds[0].matches, key=lambda m: m.id)
        assert (after_m1.stage_item_input1_id, after_m1.stage_item_input2_id) == (
            before_m1[0],
            before_m2[0],
        )
        assert (after_m2.stage_item_input1_id, after_m2.stage_item_input2_id) == (
            before_m1[1],
            before_m2[1],
        )

        # Publishing the round forbids further swaps.
        assert (
            await send_tournament_request(
                HTTPMethod.PUT,
                f"rounds/{draft_round.id}",
                auth_context,
                json={"name": draft_round.name, "is_draft": False},
            )
            == SUCCESS_RESPONSE
        )
        refused = await send_tournament_request(
            HTTPMethod.POST,
            f"rounds/{draft_round.id}/swap",
            auth_context,
            json={"match1_id": match1.id, "slot1": 1, "match2_id": match2.id, "slot2": 2},
        )
        assert refused == {"detail": "Teams can only be swapped in a draft Swiss round"}

        await assert_row_count_and_clear(orm.Round, 1)
