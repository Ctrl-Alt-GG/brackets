from http import HTTPMethod
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import event, update

from bracket import orm
from bracket.database import engine, session_scope
from bracket.logic import results
from bracket.logic import tournaments as tournament_logic
from bracket.logic.ranking import calculation, team_totals
from bracket.sql.rankings import get_ranking
from bracket.utils.id_types import StageItemId, TournamentId
from tests.integration_tests.api.flows import api_tournament
from tests.integration_tests.api.shared import send_request
from tests.integration_tests.models import AuthContext


@pytest.mark.asyncio(loop_scope="session")
async def test_the_workspace_is_for_organizers(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha", "Bravo")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 2, "Group")
        await flow.fill(group, *teams.values())

        workspace = (await flow.call(HTTPMethod.GET, "workspace"))["data"]
        assert [team["name"] for team in workspace["teams"]] == ["Alpha", "Bravo"]
        assert [item["name"] for item in workspace["stages"][0]["stage_items"]] == ["Group"]
        assert set(workspace) >= {"available_inputs", "next_stage_rankings", "standings"}

        visitor = await send_request(HTTPMethod.GET, f"tournaments/{flow.id}/workspace")
        assert visitor == {"detail": "Could not validate credentials"}


@pytest.mark.asyncio(loop_scope="session")
async def test_a_result_saved_meanwhile_shows_in_none_of_the_workspace(
    startup_and_shutdown_uvicorn_server: None,
    auth_context: AuthContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha", "Bravo")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 2, "Group")
        await flow.fill(group, *teams.values())
        await flow.activate()
        [[match]] = await flow.matches(group)

        totals = team_totals.get_team_totals

        async def save_a_result_first(*args: Any) -> Any:
            # After the stages were read, and before the results of the teams are.
            async with session_scope() as other:
                await other.execute(
                    update(orm.Match)
                    .where(orm.Match.id == match["id"])
                    .values(stage_item_input1_score=3, stage_item_input2_score=1)
                )
            return await totals(*args)

        monkeypatch.setattr(tournament_logic, "get_team_totals", save_a_result_first)
        async with session_scope(read_only=True) as session:
            workspace = await tournament_logic.get_tournament_workspace(
                session, TournamentId(flow.id)
            )

        [loaded] = workspace.stages[0].stage_items[0].rounds[0].matches
        assert not loaded.played
        assert all(team.wins == 0 and team.losses == 0 for team in workspace.teams)
        assert all(standing.wins == 0 for standing in workspace.standings[StageItemId(group)])


@pytest.mark.asyncio(loop_scope="session")
async def test_read_each_rule_list_and_calculate_each_placing_once(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha", "Bravo")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 2, "Group")
        await flow.fill(group, *teams.values())
        await flow.activate()
        [[match]] = await flow.matches(group)
        with (
            patch.object(results, "simulate", wraps=results.simulate) as simulate,
            patch.object(results, "get_ranking", wraps=get_ranking) as rules,
        ):
            assert await flow.score(match, 1, 0) == {"success": True}
            assert (simulate.call_count, rules.await_count) == (0, 0)

        async def verify(path: str, expected: list[int]) -> None:
            statements: list[str] = []

            def trace(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
                if "FROM rankings" in statement:
                    statements.append(statement)

            event.listen(engine.sync_engine, "before_cursor_execute", trace)
            try:
                with patch.object(
                    calculation,
                    "determine_team_ranking_for_stage_item",
                    wraps=calculation.determine_team_ranking_for_stage_item,
                ) as placements:
                    response = (await flow.call(HTTPMethod.GET, path))["data"]
            finally:
                event.remove(engine.sync_engine, "before_cursor_execute", trace)
            assert len(statements) == 1
            assert sorted(call.args[0].id for call in placements.call_args_list) == expected
            assert set(response["standings"]) == {str(item) for item in expected}

        await verify("details", [group])
        await verify("workspace", [group])
        final = await flow.add_stage_item(await flow.add_stage(), "SINGLE_ELIMINATION", 2, "Final")
        await flow.feed(final, group, 1, 2)
        await verify("workspace", [group, final])
        await flow.activate()
        with (
            patch.object(results, "simulate", wraps=results.simulate) as simulate,
            patch.object(results, "get_ranking", wraps=get_ranking) as rules,
        ):
            refusal = await flow.score(match, 0, 1)
            assert len(refusal["detail"]["impact"]["qualifiers"]) == 2
            assert (simulate.call_count, rules.await_count) == (1, 1)


@pytest.mark.asyncio(loop_scope="session")
async def test_custom_details_resolves_the_public_link_even_with_cached_details(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with (
        api_tournament(auth_context, "First") as first,
        api_tournament(auth_context, "Second") as second,
    ):
        link = "tournaments/by-link/Summer-Cup/details"
        missing = {"detail": 'No tournament has the Details link "Summer-Cup"'}
        settings = (await first.tournament()) | {"dashboard_endpoint": "summer-cup"}
        await first.call(HTTPMethod.PUT, json=settings)
        assert await send_request(HTTPMethod.GET, link) == missing
        settings["dashboard_public"] = True
        await first.call(HTTPMethod.PUT, json=settings)
        numeric = await first.call(HTTPMethod.GET, "details", anonymous=True)
        assert await send_request(HTTPMethod.GET, link) == numeric
        assert await send_request(HTTPMethod.GET, link.lower()) == numeric
        assert set(numeric["data"]) == {
            "tournament",
            "stages",
            "players",
            "teams",
            "rankings",
            "standings",
        }
        await first.call(HTTPMethod.PUT, json=settings | {"dashboard_endpoint": "winter-cup"})
        assert await send_request(HTTPMethod.GET, link) == missing
        await second.call(HTTPMethod.PUT, json=settings | {"name": "Second"})
        assert (await send_request(HTTPMethod.GET, link))["data"]["tournament"]["id"] == second.id
        await second.call(HTTPMethod.POST, "change-status", {"status": "ARCHIVED"})
        assert (await send_request(HTTPMethod.GET, link))["data"]["tournament"]["id"] == second.id
