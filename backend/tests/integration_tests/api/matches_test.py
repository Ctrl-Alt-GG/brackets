from http import HTTPMethod

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bracket import orm
from bracket.models.db.stage_item_inputs import (
    StageItemInputInsertable,
)
from bracket.models.enums import StageType
from bracket.sql.matches import match_without_details
from bracket.utils.types import assert_some
from tests.dummy_records import (
    DUMMY_MATCH1,
    DUMMY_RANKING1,
    DUMMY_ROUND1,
    DUMMY_STAGE1,
    DUMMY_STAGE_ITEM1,
    DUMMY_TEAM1,
    DUMMY_TEAM2,
    DUMMY_TEAM3,
    DUMMY_TOURNAMENT,
)
from tests.integration_tests.api.shared import (
    SUCCESS_RESPONSE,
    send_auth_request,
    send_tournament_request,
)
from tests.integration_tests.models import AuthContext
from tests.integration_tests.sql import (
    assert_row_count_and_clear,
    inserted_match,
    inserted_ranking,
    inserted_round,
    inserted_stage,
    inserted_stage_item,
    inserted_stage_item_input,
    inserted_team,
    inserted_tournament,
)


@pytest.mark.asyncio(loop_scope="session")
async def test_create_match(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with (
        inserted_stage(
            DUMMY_STAGE1.model_copy(
                update={"tournament_id": auth_context.tournament.id, "custom_duration_minutes": 30}
            )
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
            DUMMY_ROUND1.model_copy(
                update={"stage_item_id": stage_item_inserted.id, "is_draft": True}
            )
        ) as round_inserted,
        inserted_team(DUMMY_TEAM1, auth_context.tournament.id) as team1_inserted,
        inserted_team(DUMMY_TEAM2, auth_context.tournament.id) as team2_inserted,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=1,
                team_id=team1_inserted.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item_inserted.id,
            )
        ) as input1,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=2,
                team_id=team2_inserted.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item_inserted.id,
            )
        ) as input2,
    ):
        body = {
            "stage_item_input1_id": input1.id,
            "stage_item_input2_id": input2.id,
            "round_id": round_inserted.id,
        }
        response = await send_tournament_request(
            HTTPMethod.POST, "matches", auth_context, json=body
        )
        assert response["data"]["id"], response
        assert response["data"]["stage_item_input1_id"] == input1.id
        assert response["data"]["stage_item_input2_id"] == input2.id
        # The response holds the planned timing, with the match duration of the stage.
        assert response["data"]["start_time"] is not None
        assert response["data"]["duration_minutes"] == 30

        await assert_row_count_and_clear(orm.Match, 1)


@pytest.mark.asyncio(loop_scope="session")
async def test_delete_match(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with (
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
            DUMMY_ROUND1.model_copy(
                update={"stage_item_id": stage_item_inserted.id, "is_draft": True}
            )
        ) as round_inserted,
        inserted_team(DUMMY_TEAM1, auth_context.tournament.id) as team1_inserted,
        inserted_team(DUMMY_TEAM2, auth_context.tournament.id) as team2_inserted,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=1,
                team_id=team1_inserted.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item_inserted.id,
            )
        ) as stage_item_input1_inserted,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=2,
                team_id=team2_inserted.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item_inserted.id,
            )
        ) as stage_item_input2_inserted,
        inserted_match(
            DUMMY_MATCH1.model_copy(
                update={
                    "round_id": round_inserted.id,
                    "stage_item_input1_id": stage_item_input1_inserted.id,
                    "stage_item_input2_id": stage_item_input2_inserted.id,
                }
            )
        ) as match_inserted,
    ):
        assert (
            await send_tournament_request(
                HTTPMethod.DELETE, f"matches/{match_inserted.id}", auth_context, {}
            )
            == SUCCESS_RESPONSE
        )
        await assert_row_count_and_clear(orm.Match, 0)


@pytest.mark.asyncio(loop_scope="session")
async def test_update_match(
    session: AsyncSession, startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with (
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
        inserted_team(DUMMY_TEAM1, auth_context.tournament.id) as team1_inserted,
        inserted_team(DUMMY_TEAM2, auth_context.tournament.id) as team2_inserted,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=1,
                team_id=team1_inserted.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item_inserted.id,
            )
        ) as stage_item_input1_inserted,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=2,
                team_id=team2_inserted.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item_inserted.id,
            )
        ) as stage_item_input2_inserted,
        inserted_match(
            DUMMY_MATCH1.model_copy(
                update={
                    "round_id": round_inserted.id,
                    "stage_item_input1_id": stage_item_input1_inserted.id,
                    "stage_item_input2_id": stage_item_input2_inserted.id,
                }
            )
        ) as match_inserted,
    ):
        body = {
            "stage_item_input1_score": 42,
            "stage_item_input2_score": 24,
            "round_id": round_inserted.id,
            "expected_revision": match_inserted.revision,
        }
        assert (
            await send_tournament_request(
                HTTPMethod.PUT,
                f"matches/{match_inserted.id}",
                auth_context,
                None,
                body,
            )
            == SUCCESS_RESPONSE
        )
        updated_match = match_without_details(
            assert_some(
                await session.scalar(
                    (select(orm.Match).where(orm.Match.id == match_inserted.id)).execution_options(
                        populate_existing=True
                    )
                )
            )
        )
        assert updated_match.stage_item_input1_score == body["stage_item_input1_score"]
        assert updated_match.stage_item_input2_score == body["stage_item_input2_score"]

        await assert_row_count_and_clear(orm.Match, 1)


@pytest.mark.asyncio(loop_scope="session")
async def test_update_endpoint_custom_duration_margin(
    session: AsyncSession, startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with (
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
        inserted_team(DUMMY_TEAM1, auth_context.tournament.id) as team1_inserted,
        inserted_team(DUMMY_TEAM2, auth_context.tournament.id) as team2_inserted,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=1,
                team_id=team1_inserted.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item_inserted.id,
            )
        ) as stage_item_input1_inserted,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=2,
                team_id=team2_inserted.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item_inserted.id,
            )
        ) as stage_item_input2_inserted,
        inserted_match(
            DUMMY_MATCH1.model_copy(
                update={
                    "round_id": round_inserted.id,
                    "stage_item_input1_id": stage_item_input1_inserted.id,
                    "stage_item_input2_id": stage_item_input2_inserted.id,
                    "custom_duration_minutes": 20,
                    "custom_margin_minutes": 10,
                }
            )
        ) as match_inserted,
    ):
        body = {
            "round_id": round_inserted.id,
            "custom_duration_minutes": 30,
            "custom_margin_minutes": 20,
            "expected_revision": match_inserted.revision,
        }
        assert (
            await send_tournament_request(
                HTTPMethod.PUT,
                f"matches/{match_inserted.id}",
                auth_context,
                None,
                body,
            )
            == SUCCESS_RESPONSE
        )
        updated_match = match_without_details(
            assert_some(
                await session.scalar(
                    (select(orm.Match).where(orm.Match.id == match_inserted.id)).execution_options(
                        populate_existing=True
                    )
                )
            )
        )
        assert updated_match.custom_duration_minutes == body["custom_duration_minutes"]
        assert updated_match.custom_margin_minutes == body["custom_margin_minutes"]

        await assert_row_count_and_clear(orm.Match, 1)


@pytest.mark.asyncio(loop_scope="session")
async def test_create_match_for_team_already_playing_in_round(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    tournament_id = auth_context.tournament.id
    async with (
        inserted_stage(DUMMY_STAGE1.model_copy(update={"tournament_id": tournament_id})) as stage,
        inserted_stage_item(
            DUMMY_STAGE_ITEM1.model_copy(
                update={
                    "stage_id": stage.id,
                    "ranking_id": auth_context.ranking.id,
                    "type": StageType.SWISS,
                }
            )
        ) as stage_item,
        inserted_round(
            DUMMY_ROUND1.model_copy(update={"stage_item_id": stage_item.id, "is_draft": True})
        ) as round_,
        inserted_team(DUMMY_TEAM1, tournament_id) as team1,
        inserted_team(DUMMY_TEAM2, tournament_id) as team2,
        inserted_team(DUMMY_TEAM3, tournament_id) as team3,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=1, team_id=team1.id, tournament_id=tournament_id, stage_item_id=stage_item.id
            )
        ) as input1,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=2, team_id=team2.id, tournament_id=tournament_id, stage_item_id=stage_item.id
            )
        ) as input2,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=3, team_id=team3.id, tournament_id=tournament_id, stage_item_id=stage_item.id
            )
        ) as input3,
        inserted_match(
            DUMMY_MATCH1.model_copy(
                update={
                    "round_id": round_.id,
                    "stage_item_input1_id": input1.id,
                    "stage_item_input2_id": input2.id,
                }
            )
        ),
    ):
        response = await send_tournament_request(
            HTTPMethod.POST,
            "matches",
            auth_context,
            json={
                "round_id": round_.id,
                "stage_item_input1_id": input3.id,
                "stage_item_input2_id": input1.id,
            },
        )
        assert response == {"detail": "One of these teams already has a match in this round"}

        await assert_row_count_and_clear(orm.Match, 1)


@pytest.mark.asyncio(loop_scope="session")
async def test_update_match_of_other_tournament(
    session: AsyncSession, startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with (
        inserted_tournament(
            DUMMY_TOURNAMENT.model_copy(update={"dashboard_endpoint": None}), auth_context.user.id
        ) as other_tournament,
        inserted_ranking(
            DUMMY_RANKING1.model_copy(update={"tournament_id": other_tournament.id})
        ) as other_ranking,
        inserted_stage(
            DUMMY_STAGE1.model_copy(update={"tournament_id": other_tournament.id})
        ) as stage,
        inserted_stage_item(
            DUMMY_STAGE_ITEM1.model_copy(
                update={"stage_id": stage.id, "ranking_id": other_ranking.id}
            )
        ) as stage_item,
        inserted_round(DUMMY_ROUND1.model_copy(update={"stage_item_id": stage_item.id})) as round_,
        inserted_match(
            DUMMY_MATCH1.model_copy(
                update={
                    "round_id": round_.id,
                    "stage_item_input1_id": None,
                    "stage_item_input2_id": None,
                }
            )
        ) as match,
    ):
        response = await send_tournament_request(
            HTTPMethod.PUT,
            f"matches/{match.id}",
            auth_context,
            json={
                "round_id": round_.id,
                "stage_item_input1_score": 99,
                "expected_revision": match.revision,
            },
        )
        assert response == {"detail": f"Could not find match with id {match.id}"}

        unchanged_match = match_without_details(
            assert_some(
                await session.scalar(
                    (select(orm.Match).where(orm.Match.id == match.id)).execution_options(
                        populate_existing=True
                    )
                )
            )
        )
        assert unchanged_match.stage_item_input1_score == DUMMY_MATCH1.stage_item_input1_score


@pytest.mark.asyncio(loop_scope="session")
async def test_match_changes_history_and_immediate_cache_invalidation(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    """Match corrections expose their audit trail and immediately invalidate cached details."""
    async with (
        inserted_stage(
            DUMMY_STAGE1.model_copy(update={"tournament_id": auth_context.tournament.id})
        ) as stage,
        inserted_stage_item(
            DUMMY_STAGE_ITEM1.model_copy(
                update={"stage_id": stage.id, "ranking_id": auth_context.ranking.id}
            )
        ) as stage_item,
        inserted_round(DUMMY_ROUND1.model_copy(update={"stage_item_id": stage_item.id})) as round_,
        inserted_team(DUMMY_TEAM1, auth_context.tournament.id) as team1,
        inserted_team(DUMMY_TEAM2, auth_context.tournament.id) as team2,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=1,
                team_id=team1.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item.id,
            )
        ) as input1,
        inserted_stage_item_input(
            StageItemInputInsertable(
                slot=2,
                team_id=team2.id,
                tournament_id=auth_context.tournament.id,
                stage_item_id=stage_item.id,
            )
        ) as input2,
        inserted_match(
            DUMMY_MATCH1.model_copy(
                update={
                    "round_id": round_.id,
                    "stage_item_input1_id": input1.id,
                    "stage_item_input2_id": input2.id,
                }
            )
        ) as match,
    ):
        # Prime the details cache.
        before = await send_tournament_request(HTTPMethod.GET, "details", auth_context)
        assert before["data"]["teams"][0]["name"] in {"Team 1", "Team 2"}

        # Rename a team and verify details reflects it immediately without waiting for TTL.
        renamed = await send_auth_request(
            HTTPMethod.PUT,
            f"teams/{team1.id}",
            auth_context,
            json={"name": "Renamed Squad", "members": []},
        )
        assert renamed["data"]["name"] == "Renamed Squad"
        after_rename = await send_tournament_request(HTTPMethod.GET, "details", auth_context)
        assert "Renamed Squad" in {team["name"] for team in after_rename["data"]["teams"]}

        # Enter a score, then correct it with a reason, and read the change log.
        assert (
            await send_tournament_request(
                HTTPMethod.PUT,
                f"matches/{match.id}",
                auth_context,
                json={
                    "score_only": True,
                    "expected_revision": match.revision,
                    "stage_item_input1_score": 13,
                    "stage_item_input2_score": 8,
                },
            )
            == SUCCESS_RESPONSE
        )
        assert (
            await send_tournament_request(
                HTTPMethod.PUT,
                f"matches/{match.id}",
                auth_context,
                json={
                    "score_only": True,
                    "expected_revision": match.revision + 1,
                    "stage_item_input1_score": 13,
                    "stage_item_input2_score": 10,
                    "reason": "Fixed scoreboard typo",
                },
            )
            == SUCCESS_RESPONSE
        )

        # Details immediately shows the corrected score.
        after_score = await send_tournament_request(HTTPMethod.GET, "details", auth_context)
        live_match = after_score["data"]["stages"][0]["stage_items"][0]["rounds"][0]["matches"][0]
        assert live_match["stage_item_input2_score"] == 10

        changes = await send_tournament_request(
            HTTPMethod.GET, f"matches/{match.id}/changes", auth_context
        )
        assert len(changes["data"]) == 2
        latest = changes["data"][0]
        assert latest["reason"] == "Fixed scoreboard typo"
        assert latest["user_name"] == auth_context.user.name
        assert latest["before_score1"] == 13
        assert latest["before_score2"] == 8
        assert latest["after_score1"] == 13
        assert latest["after_score2"] == 10
