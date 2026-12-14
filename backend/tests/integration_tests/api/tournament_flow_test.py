from datetime import timedelta
from http import HTTPMethod
from unittest.mock import patch

import pytest
from limits import RateLimitItemPerMinute
from sqlalchemy import update

from bracket import orm
from bracket.database import session_scope
from bracket.logic import results, stage_items, teams
from bracket.logic.participation import follow_rosters
from bracket.logic.planning.matches import schedule_all_matches
from bracket.sql.stages import get_full_tournament_details
from bracket.sql.teams import sql_replace_team_members
from bracket.utils import rate_limit
from bracket.utils.types import JsonDict
from tests.integration_tests.api.flows import api_tournament, names, parse_time, result
from tests.integration_tests.api.shared import SUCCESS_RESPONSE
from tests.integration_tests.models import AuthContext


@pytest.mark.asyncio(loop_scope="session")
async def test_open_group_slot_keeps_the_workspace_usable(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    """
    A final that takes "#4 of the group" while the group has an open slot can't be decided yet.
    The workspace loads this on every page, so it must still answer, and say what is wrong when
    the organizer tries to start the final.
    """
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha", "Bravo", "Charlie", "Delta")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 4, "Group")
        final = await flow.add_stage_item(await flow.add_stage(), "SINGLE_ELIMINATION", 2, "Final")
        await flow.fill(group, teams["Alpha"], teams["Bravo"], teams["Charlie"])
        await flow.feed(final, group, 1, 4)
        await flow.activate()

        preview = await flow.call(HTTPMethod.GET, "next_stage_rankings")
        activation = await flow.activate()

        await flow.set_slot(group, 4, {"team_id": teams["Delta"]})
        preview_when_filled = await flow.call(HTTPMethod.GET, "next_stage_rankings")

    # Only the slot that can be decided is in the preview.
    assert [update["stage_item_input"]["slot"] for update in preview["data"][str(final)]] == [1]
    assert activation == {
        "detail": (
            "Slot 2 of Final takes #4 of Group, which doesn't have that many teams. Assign the "
            "missing teams in the current stage, or change the slot."
        )
    }
    assert len(preview_when_filled["data"][str(final)]) == 2


@pytest.mark.asyncio(loop_scope="session")
async def test_going_back_a_stage_asks_before_discarding_results(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha", "Bravo", "Charlie", "Delta")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 4, "Group")
        bracket = await flow.add_stage_item(
            await flow.add_stage(), "SINGLE_ELIMINATION", 4, "Playoffs"
        )
        await flow.fill(group, *teams.values())
        await flow.feed(bracket, group, 1, 2, 3, 4)
        await flow.activate()
        for round_matches in await flow.matches(group):
            for index, match in enumerate(round_matches):
                await flow.score(match, 2, 1 if index == 0 else 0)
        await flow.activate()
        semi_finals, _ = await flow.matches(bracket)
        for match in semi_finals:
            await flow.score(match, 3, 1)
        played = await flow.matches(bracket)

        refused = await flow.activate("previous")
        after_refusal = await flow.matches(bracket)

        confirmed = await flow.activate("previous", discard_results=True)
        cleared = await flow.matches(bracket)

    assert all(name is not None for name in names(played[1][0]))
    assert refused == {
        "detail": (
            "Going back discards what 2 matches of Stage recorded: their results, games and "
            "server configs. Confirm that they can be discarded."
        )
    }
    assert [result(match) for match in after_refusal[0]] == [(3, 1), (3, 1)]

    assert confirmed == SUCCESS_RESPONSE
    assert [result(match) for match in cleared[0]] == [(0, 0), (0, 0)]
    # The teams that had advanced are released, also from the final they had reached.
    assert [names(match) for match in cleared[0]] == [(None, None), (None, None)]
    assert cleared[1][0]["stage_item_input1_id"] is None
    assert cleared[1][0]["stage_item_input2_id"] is None


@pytest.mark.asyncio(loop_scope="session")
async def test_going_back_resets_swiss_ratings_in_released_slots(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha", "Bravo")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 2, "Group")
        swiss = await flow.add_stage_item(await flow.add_stage(), "SWISS", 2, "Swiss")
        await flow.fill(group, *teams.values())
        await flow.feed(swiss, group, 1, 2)
        await flow.activate()
        await flow.score((await flow.matches(group))[0][0], 2, 0)
        await flow.activate()
        await flow.call(HTTPMethod.POST, "rounds", {"stage_item_id": swiss})
        round_ = (await flow.stage_item(swiss))["rounds"][0]
        await flow.call(
            HTTPMethod.PUT, f"rounds/{round_['id']}", {"name": round_["name"], "is_draft": False}
        )
        await flow.score((await flow.matches(swiss))[0][0], 2, 0)
        rated = (await flow.stage_item(swiss))["inputs"]

        await flow.activate("previous", discard_results=True)
        released = (await flow.stage_item(swiss))["inputs"]
        await flow.activate()
        reactivated = (await flow.stage_item(swiss))["inputs"]

    assert sorted(float(input_["points"]) for input_ in rated) == [1184, 1216]
    assert all(input_["team_id"] is None for input_ in released)
    for inputs in (released, reactivated):
        assert all(float(input_["points"]) == 1200 for input_ in inputs)
        assert all(input_["wins"] == input_["draws"] == input_["losses"] == 0 for input_ in inputs)


@pytest.mark.asyncio(loop_scope="session")
async def test_correcting_a_knockout_result_discards_what_followed_from_it(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("A", "B", "C", "D")
        bracket = await flow.add_stage_item(
            await flow.add_stage(), "SINGLE_ELIMINATION", 4, "Bracket"
        )
        await flow.fill(bracket, *teams.values())
        await flow.activate()
        (semi_final1, semi_final2), (final,) = await flow.matches(bracket)
        await flow.score(semi_final1, 2, 0)
        await flow.score(semi_final2, 2, 0)
        await flow.score((await flow.matches(bracket))[1][0], 3, 1)

        # The same winner with another score changes nothing further down.
        await flow.score(semi_final1, 5, 4)
        final_after_same_winner = (await flow.matches(bracket))[1][0]

        # Another winner takes the final's result back, which the organizer reviews first.
        preview = await flow.score(semi_final1, 0, 2)
        final_after_preview = (await flow.matches(bracket))[1][0]
        await flow.score(semi_final1, 0, 2, acknowledge=True)
        final_after_other_winner = (await flow.matches(bracket))[1][0]

        draw = await flow.score(semi_final2, 1, 1)
        scoreless = await flow.score(semi_final2, 0, 0, scoreless_result=True)
        too_high = await flow.score(semi_final2, 100_001, 0)
        # A score never moves a match: the round in the body, if any, is ignored.
        await flow.score(semi_final2, 2, 0, round_id=final["round_id"])
        rounds = await flow.matches(bracket)

    assert names(final_after_same_winner) == ("A", "C")
    assert result(final_after_same_winner) == (3, 1)

    assert preview["detail"]["code"] == "impact_not_acknowledged"
    [impacted] = preview["detail"]["impact"]["matches"]
    assert impacted["match_id"] == final["id"]
    assert (impacted["teams_before"], impacted["teams_after"]) == (["A", "C"], ["B", "C"])
    assert (impacted["stage_item_input1_score"], impacted["stage_item_input2_score"]) == (3, 1)
    assert final_after_preview == final_after_same_winner

    assert names(final_after_other_winner) == ("B", "C")
    assert result(final_after_other_winner) == (0, 0)
    assert final_after_other_winner["played"] is False

    knockout_needs_winner = {
        "detail": "A knockout match needs a winner. Enter the score after overtime or the tiebreak."
    }
    assert draw == knockout_needs_winner
    assert scoreless == knockout_needs_winner
    assert too_high["detail"][0]["loc"] == ["body", "stage_item_input1_score"]
    assert [len(round_matches) for round_matches in rounds] == [2, 1]


@pytest.mark.asyncio(loop_scope="session")
async def test_deleting_a_stage_item_opens_the_slots_it_fed(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha", "Bravo", "Charlie", "Delta")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 4, "Group")
        final_stage = await flow.add_stage()
        final = await flow.add_stage_item(final_stage, "SINGLE_ELIMINATION", 2, "Final")
        await flow.fill(group, *teams.values())
        await flow.feed(final, group, 1, 2)
        await flow.activate()
        for round_matches in await flow.matches(group):
            for match in round_matches:
                await flow.score(match, 2, 0)
        await flow.activate()
        await flow.score((await flow.matches(final))[0][0], 2, 1)

        with_results = await flow.call(HTTPMethod.DELETE, f"stage_items/{group}")

        await flow.call(HTTPMethod.DELETE, f"stage_items/{final}")
        swiss = await flow.add_stage_item(final_stage, "SWISS", 4, "Swiss finals")
        await flow.feed(swiss, group, 1, 2, 3, 4)
        without_results = await flow.call(HTTPMethod.DELETE, f"stage_items/{group}")
        swiss_inputs = (await flow.stage_item(swiss))["inputs"]

    assert with_results == {
        "detail": "Final takes teams from this stage item and already has results. Delete it first."
    }
    assert without_results == SUCCESS_RESPONSE
    # The slots stay, and are open again.
    assert [input_["slot"] for input_ in swiss_inputs] == [1, 2, 3, 4]
    assert all(
        input_["team_id"] is None and input_["winner_from_stage_item_id"] is None
        for input_ in swiss_inputs
    )


@pytest.mark.asyncio(loop_scope="session")
async def test_goalless_result_counts_as_played(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    """0-0 normally reads as "not played yet". A match that ended 0-0 can be recorded as such."""
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha", "Bravo")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 2, "Group")
        await flow.fill(group, *teams.values())
        await flow.activate()
        match = (await flow.matches(group))[0][0]

        await flow.score(match, 0, 0)
        unplayed = (await flow.matches(group))[0][0]
        progress_unplayed = await flow.tournament()

        await flow.score(match, 0, 0, scoreless_result=True)
        played = (await flow.matches(group))[0][0]
        standings = (await flow.call(HTTPMethod.GET, "standings"))["data"][str(group)]
        progress_played = await flow.tournament()

        # A score is a result by itself, so the marker isn't kept next to one.
        await flow.score(match, 1, 0, scoreless_result=True)
        scored = (await flow.matches(group))[0][0]

    assert unplayed["played"] is False
    assert (progress_unplayed["matches_total"], progress_unplayed["matches_played"]) == (1, 0)
    assert played["played"] is True
    assert [(standing["draws"], standing["wins"]) for standing in standings] == [(1, 0), (1, 0)]
    assert (progress_played["matches_total"], progress_played["matches_played"]) == (1, 1)
    assert progress_played["last_match_end"] == "2030-06-01T10:35:00Z"
    assert (scored["played"], scored["scoreless_result"]) == (True, False)


@pytest.mark.asyncio(loop_scope="session")
async def test_delaying_the_schedule_moves_what_is_still_to_be_played(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha", "Bravo", "Charlie", "Delta")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 4, "Group")
        final = await flow.add_stage_item(await flow.add_stage(), "SINGLE_ELIMINATION", 2, "Final")
        await flow.fill(group, *teams.values())
        await flow.feed(final, group, 1, 2)

        def starts(rounds: list[list[dict]]) -> list:  # type: ignore[type-arg]
            return [parse_time(round_matches[0]["start_time"]) for round_matches in rounds]

        planned = starts(await flow.matches(group)) + starts(await flow.matches(final))

        # Nothing has been played: the tournament itself starts later.
        await flow.call(HTTPMethod.POST, "delay_schedule", {"minutes": 20})
        all_delayed = starts(await flow.matches(group)) + starts(await flow.matches(final))
        tournament_start = parse_time((await flow.tournament())["start_time"])

        await flow.activate()
        for match in (await flow.matches(group))[0]:
            await flow.score(match, 2, 0)
        # The first round is played: the rounds after it move, and the final with them.
        await flow.call(HTTPMethod.POST, "delay_schedule", {"minutes": 15})
        rest_delayed = starts(await flow.matches(group)) + starts(await flow.matches(final))

        for round_matches in (await flow.matches(group))[1:]:
            for match in round_matches:
                await flow.score(match, 2, 0)
        # Only the final is left, which starts when the group ends.
        await flow.call(HTTPMethod.POST, "delay_schedule", {"minutes": 10})
        final_delayed = starts(await flow.matches(group)) + starts(await flow.matches(final))

        await flow.activate()
        await flow.score((await flow.matches(final))[0][0], 2, 1)
        nothing_left = await flow.call(HTTPMethod.POST, "delay_schedule", {"minutes": 10})
        zero = await flow.call(HTTPMethod.POST, "delay_schedule", {"minutes": 0})

    def moved(by: list[int]) -> list:  # type: ignore[type-arg]
        return [start + timedelta(minutes=minutes) for start, minutes in zip(planned, by)]

    assert all_delayed == moved([20, 20, 20, 20])
    assert tournament_start == planned[0] + timedelta(minutes=20)
    assert rest_delayed == moved([20, 35, 35, 35])
    assert final_delayed == moved([20, 35, 35, 45])
    assert nothing_left == {
        "detail": "Every round has started already, so there is nothing left to move"
    }
    assert zero["detail"][0]["msg"].endswith("Enter how many minutes to move the schedule by")


@pytest.mark.asyncio(loop_scope="session")
async def test_moving_remaining_rounds_earlier_requires_enough_break_time(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("A", "B", "C", "D")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 4, "Group")
        await flow.fill(group, *teams.values())
        for match in (await flow.matches(group))[0]:
            await flow.score(match, 2, 0)
        planned = await flow.matches(group)

        refused = await flow.call(HTTPMethod.POST, "delay_schedule", {"minutes": -15})
        after_refusal = await flow.matches(group)
        accepted = await flow.call(HTTPMethod.POST, "delay_schedule", {"minutes": -5})
        moved = await flow.matches(group)

    assert refused == {
        "detail": (
            "The remaining rounds can move earlier by at most 5 minutes without overlapping "
            "the previous round."
        )
    }
    assert after_refusal == planned
    assert accepted == SUCCESS_RESPONSE
    assert moved[0][0]["start_time"] == planned[0][0]["start_time"]
    assert all(
        parse_time(after[0]["start_time"])
        == parse_time(before[0]["start_time"]) - timedelta(minutes=5)
        for before, after in zip(planned[1:], moved[1:])
    )


@pytest.mark.asyncio(loop_scope="session")
async def test_delaying_the_schedule_leaves_the_round_being_played(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    """Groups play side by side: a result in one of them means that round is on in all of them."""
    async with api_tournament(auth_context) as flow:
        teams = list((await flow.add_teams(*(f"Team {number}" for number in range(8)))).values())
        stage = await flow.add_stage()
        group_a = await flow.add_stage_item(stage, "ROUND_ROBIN", 4, "Group A")
        group_b = await flow.add_stage_item(stage, "ROUND_ROBIN", 4, "Group B")
        await flow.fill(group_a, *teams[:4])
        await flow.fill(group_b, *teams[4:])
        await flow.activate()

        async def starts() -> list:  # type: ignore[type-arg]
            return [
                parse_time(round_matches[0]["start_time"])
                for group in (group_a, group_b)
                for round_matches in await flow.matches(group)
            ]

        planned = await starts()
        for group in (group_a, group_b):
            for match in (await flow.matches(group))[0]:
                await flow.score(match, 2, 0)
        # The second round is under way: one match of one group has its result.
        await flow.score((await flow.matches(group_a))[1][0], 1, 0)
        await flow.call(HTTPMethod.POST, "delay_schedule", {"minutes": 15})
        delayed = await starts()

    late = timedelta(minutes=15)
    assert delayed == [
        *planned[:2],
        planned[2] + late,
        *planned[3:5],
        planned[5] + late,
    ]


@pytest.mark.asyncio(loop_scope="session")
async def test_assigning_a_team_to_parallel_groups_shows_a_conflict(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha", "Bravo", "Charlie", "Delta")
        stage = await flow.add_stage()
        group_a = await flow.add_stage_item(stage, "ROUND_ROBIN", 2, "Group A")
        group_b = await flow.add_stage_item(stage, "ROUND_ROBIN", 2, "Group B")
        await flow.fill(group_a, teams["Alpha"], teams["Bravo"])
        await flow.fill(group_b, teams["Alpha"], teams["Charlie"])
        matches = [(await flow.matches(group))[0][0]["id"] for group in (group_a, group_b)]
        conflicting = await flow.conflicts()

        await flow.set_slot(group_b, 1, {"team_id": teams["Delta"]})
        resolved = await flow.conflicts()

    assert conflicting == [
        {
            "match_id": match_id,
            "team_id": teams["Alpha"],
            "player_ids": [],
            "other_match_id": other_match_id,
            "other_tournament_id": flow.id,
            "other_tournament_name": "Flow tournament",
        }
        for match_id, other_match_id in (matches, matches[::-1])
    ]
    assert resolved == []


@pytest.mark.asyncio(loop_scope="session")
async def test_details_are_one_answer_for_everyone(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha, Anna, Adam", "Bravo, Bea")
        swiss = await flow.add_stage_item(await flow.add_stage(), "SWISS", 2, "Swiss")
        await flow.fill(swiss, *teams.values())
        await flow.activate()
        await flow.call(HTTPMethod.POST, "rounds", {"name": None, "stage_item_id": swiss})

        details = (await flow.call(HTTPMethod.GET, "details", anonymous=True))["data"]
        visitor = await flow.call(HTTPMethod.GET, "access", anonymous=True)
        organizer = await flow.call(HTTPMethod.GET, "access")

    assert details["tournament"]["id"] == flow.id
    assert sorted(player["name"] for player in details["players"]) == ["Adam", "Anna", "Bea"]
    assert [team["name"] for team in details["teams"]] == ["Alpha", "Bravo"]
    assert len(details["rankings"]) == 1
    assert len(details["standings"][str(swiss)]) == 2
    # The round that was drawn is still a draft, which only organizers see.
    assert details["stages"][0]["stage_items"][0]["rounds"] == []
    assert visitor == {"data": {"can_manage": False}}
    assert organizer == {"data": {"can_manage": True}}


@pytest.mark.asyncio(loop_scope="session")
async def test_a_player_is_an_active_member_of_one_team_per_tournament(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha, Anna", "Bravo")
        [anna] = (await flow.call(HTTPMethod.GET, "players"))["data"]["players"]

        def roster(*, active: bool) -> JsonDict:
            return {"name": "Bravo", "members": [{"player_id": anna["id"], "active": active}]}

        refused = await flow.call_shared(
            HTTPMethod.PUT, f"teams/{teams['Bravo']}", roster(active=True)
        )
        on_the_bench = await flow.call_shared(
            HTTPMethod.PUT, f"teams/{teams['Bravo']}", roster(active=False)
        )
        lineup = (await flow.call(HTTPMethod.GET, "players"))["data"]["players"]

    assert refused == {
        "detail": (
            "Anna can't play for both Alpha and Bravo in Flow tournament. A player can be an "
            "active member of only one of a tournament's teams."
        )
    }
    assert [
        (member["player"]["name"], member["active"]) for member in on_the_bench["data"]["members"]
    ] == [("Anna", False)]
    assert [(player["name"], player["team_id"]) for player in lineup] == [("Anna", teams["Alpha"])]


@pytest.mark.asyncio(loop_scope="session")
async def test_tournament_keeps_a_ranking_and_brackets_a_power_of_two(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        ranking = (await flow.call(HTTPMethod.GET, "rankings"))["data"][0]
        last_ranking = await flow.call(HTTPMethod.DELETE, f"rankings/{ranking['id']}")

        six_teams = await flow.call(
            HTTPMethod.POST,
            "stage_items",
            {
                "stage_id": await flow.add_stage(),
                "name": "Bracket",
                "type": "SINGLE_ELIMINATION",
                "team_count": 6,
                "ranking_id": None,
            },
        )

    assert last_ranking == {"detail": "A tournament needs at least one ranking"}
    assert six_teams["detail"][0]["msg"].endswith(
        "A single elimination bracket has 2, 4, 8, 16, 32 teams"
    )


@pytest.mark.asyncio(loop_scope="session")
async def test_going_back_before_any_stage_is_active_is_refused(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    """Going back without an active stage would jump to the last stage, past every other one."""
    async with api_tournament(auth_context) as flow:
        await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 2, "Group")
        await flow.add_stage_item(await flow.add_stage(), "SINGLE_ELIMINATION", 2, "Final")

        refused = await flow.activate("previous")
        stages = await flow.stages()

    assert refused == {
        "detail": "No stage is active yet, so there is no previous stage to go back to"
    }
    assert [stage["is_active"] for stage in stages] == [False, False]


@pytest.mark.asyncio(loop_scope="session")
async def test_a_place_that_seeding_decided_is_pointed_out(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    """
    Teams that are level on every criterion are separated by their slots. The organizer sees it
    before activating the next stage, where it decides who goes through.
    """
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha", "Bravo", "Charlie")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 3, "Group")
        final = await flow.add_stage_item(await flow.add_stage(), "SINGLE_ELIMINATION", 2, "Final")
        await flow.fill(group, *teams.values())
        await flow.feed(final, group, 1, 2)
        await flow.activate()
        for round_matches in await flow.matches(group):
            for match in round_matches:
                await flow.score(match, 1, 1)

        preview = await flow.call(HTTPMethod.GET, "next_stage_rankings")

    # The first two both reach the final, so their tie decides nothing. The second one goes
    # through instead of the third only by seeding.
    assert [
        (update["team"]["name"], (update["tied_team"] or {}).get("name"))
        for update in preview["data"][str(final)]
    ] == [("Alpha", None), ("Bravo", "Charlie")]


@pytest.mark.asyncio(loop_scope="session")
async def test_a_team_that_would_take_two_slots_of_a_stage_item_stops_the_activation(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    """A team that was put into two groups can win both, but can't take two slots of the final."""
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha", "Bravo", "Charlie")
        groups = await flow.add_stage()
        group_a = await flow.add_stage_item(groups, "ROUND_ROBIN", 2, "Group A")
        group_b = await flow.add_stage_item(groups, "ROUND_ROBIN", 2, "Group B")
        final = await flow.add_stage_item(await flow.add_stage(), "SINGLE_ELIMINATION", 2, "Final")
        await flow.fill(group_a, teams["Alpha"], teams["Bravo"])
        await flow.fill(group_b, teams["Alpha"], teams["Charlie"])
        await flow.set_slot(final, 1, {"winner_from_stage_item_id": group_a, "winner_position": 1})
        await flow.set_slot(final, 2, {"winner_from_stage_item_id": group_b, "winner_position": 1})
        await flow.activate()
        for group in (group_a, group_b):
            match = (await flow.matches(group))[0][0]
            alpha_first = names(match)[0] == "Alpha"
            await flow.score(match, 1 if alpha_first else 0, 0 if alpha_first else 1)

        refused = await flow.activate()
        stages = await flow.stages()

    assert refused == {
        "detail": (
            "Alpha would take slot 1 (Group A #1) and slot 2 (Group B #1) of Final, but a team "
            "can have only one slot in it. Change one of those slots, then activate the stage."
        )
    }
    assert [stage["is_active"] for stage in stages] == [True, False]


@pytest.mark.asyncio(loop_scope="session")
async def test_a_match_gets_a_result_once_both_teams_are_known(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    """A score against an open slot would count against nobody, or let a team through unplayed."""
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Alpha", "Bravo")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 2, "Group")
        await flow.fill(group, teams["Alpha"])
        match = (await flow.matches(group))[0][0]

        refused = [
            await flow.score(match, 1, 0),
            await flow.score(match, 0, 0, scoreless_result=True),
        ]
        cleared = await flow.score(match, 0, 0)

    expected = {"detail": "A match can only get a result once both of its teams are known"}
    assert refused == [expected, expected]
    assert cleared == SUCCESS_RESPONSE


@pytest.mark.asyncio(loop_scope="session")
async def test_only_swiss_rounds_can_be_drafts(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    """A withdrawn round robin round would vanish from the Details pages for good."""
    async with api_tournament(auth_context) as flow:
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 2, "Group")
        round_ = (await flow.stage_item(group))["rounds"][0]
        path = f"rounds/{round_['id']}"

        refused = await flow.call(HTTPMethod.PUT, path, {"name": round_["name"], "is_draft": True})
        renamed = await flow.call(HTTPMethod.PUT, path, {"name": "Opening", "is_draft": False})
        after = (await flow.stage_item(group))["rounds"][0]

    assert refused == {
        "detail": (
            "The rounds of a round robin are always published. Only Swiss rounds can be drafts."
        )
    }
    assert renamed == SUCCESS_RESPONSE
    assert (after["name"], after["is_draft"]) == ("Opening", False)


@pytest.mark.asyncio(loop_scope="session")
async def test_a_player_has_results_of_their_own_in_every_tournament(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    """Ann plays in both tournaments, as the same player, but only wins in the first one."""
    async with (
        api_tournament(auth_context, "First cup") as first,
        api_tournament(auth_context, "Second cup") as second,
    ):
        teams = await first.add_teams("Alpha,Ann", "Bravo,Ben")
        group = await first.add_stage_item(await first.add_stage(), "ROUND_ROBIN", 2, "Group")
        await first.fill(group, *teams.values())
        match = (await first.matches(group))[0][0]
        alpha_first = names(match)[0] == "Alpha"
        await first.score(match, 2 if alpha_first else 0, 0 if alpha_first else 2)
        await second.add_teams("Gamma,ann")

        def ann(players: list[JsonDict]) -> JsonDict:
            return next(player for player in players if player["name"] == "Ann")

        in_first = ann((await first.call(HTTPMethod.GET, "players"))["data"]["players"])
        in_second = ann((await second.call(HTTPMethod.GET, "players"))["data"]["players"])

    assert in_first["id"] == in_second["id"]
    assert (in_first["wins"], in_first["losses"]) == (1, 0)
    assert (in_second["wins"], in_second["losses"]) == (0, 0)


@pytest.mark.asyncio(loop_scope="session")
async def test_visitors_who_keep_asking_for_replayed_matches_are_limited(
    startup_and_shutdown_uvicorn_server: None,
    auth_context: AuthContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Those answers replay every match. The Details pages read one cached answer instead, so only
    a visitor who asks for them directly, again and again, reaches the limit. Organizers don't.
    """
    monkeypatch.setattr(
        rate_limit, "VISITOR_READ_LIMIT", RateLimitItemPerMinute(3, namespace="visitor_reads_test")
    )
    async with api_tournament(auth_context) as flow:
        visitor = [
            await flow.call(HTTPMethod.GET, endpoint, anonymous=True)
            for endpoint in ("players", "teams", "standings", "stages?no_draft_rounds=true")
        ]
        organizer = [await flow.call(HTTPMethod.GET, "players") for _ in range(4)]
        details = await flow.call(HTTPMethod.GET, "details", anonymous=True)

    assert all("data" in response for response in visitor[:3])
    assert visitor[3] == {"detail": "Too many requests. Try again in a minute."}
    assert all("data" in response for response in organizer)
    assert "data" in details


@pytest.mark.asyncio(loop_scope="session")
async def test_delaying_remaining_rounds_respects_the_maximum_break(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("A", "B", "C")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 3, "Group")
        await flow.fill(group, *teams.values())
        await flow.score((await flow.matches(group))[0][0], 2, 0)
        before = await flow.matches(group)
        refused = await flow.call(HTTPMethod.POST, "delay_schedule", {"minutes": 1440})
        assert await flow.matches(group) == before
        accepted = await flow.call(HTTPMethod.POST, "delay_schedule", {"minutes": 1435})
        after = await flow.matches(group)
        repeated = await flow.call(HTTPMethod.POST, "delay_schedule", {"minutes": 1})
        assert await flow.matches(group) == after
    assert refused == {
        "detail": (
            "The remaining rounds can move later by at most 1435 minutes without exceeding "
            "the maximum break of 1440 minutes."
        )
    }
    assert accepted == SUCCESS_RESPONSE
    assert after[0][0]["custom_margin_minutes"] == 1440
    assert repeated == {
        "detail": (
            "The remaining rounds can move later by at most 0 minutes without exceeding "
            "the maximum break of 1440 minutes."
        )
    }


@pytest.mark.asyncio(loop_scope="session")
async def test_only_the_final_competitors_and_timing_are_scheduled(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        participants = await flow.add_teams("A", "B", "C", "D")
        cup = await flow.add_stage_item(await flow.add_stage(), "SINGLE_ELIMINATION", 4, "Cup")
        await flow.fill(cup, *participants.values())
        await flow.activate()
        (semi, _), [final] = await flow.matches(cup)
        with patch.object(results, "schedule_all_matches", wraps=schedule_all_matches) as schedule:
            assert await flow.score(semi, 1, 0, custom_duration_minutes=50) == SUCCESS_RESPONSE
            assert schedule.await_count == 1
            assert await flow.score(semi, 1, 0, score_only=True) == SUCCESS_RESPONSE
            refused = await flow.score(semi, 0, 1, custom_duration_minutes=90)
            assert refused["detail"]["code"] == "impact_not_acknowledged"
            assert schedule.await_count == 1
            assert await flow.score(semi, 1, 0, custom_duration_minutes=40) == SUCCESS_RESPONSE
            assert schedule.await_count == 2

        planned = await flow.find_match(final["id"], "start_time")
        assert parse_time(planned) == parse_time(semi["start_time"]) + timedelta(minutes=45)
        # A deliberate external discrepancy persists until a recalculation is requested.
        async with session_scope() as session:
            await session.execute(
                update(orm.Match).where(orm.Match.id == final["id"]).values(start_time=None)
            )
        settings = await flow.tournament()
        assert (
            await flow.call(HTTPMethod.PUT, json=settings | {"name": "New Cup"}) == SUCCESS_RESPONSE
        )
        with patch.object(
            stage_items, "get_full_tournament_details", wraps=get_full_tournament_details
        ) as load:
            assert (
                await flow.call(HTTPMethod.PUT, f"stage_items/{cup}", {"name": "New bracket"})
                == SUCCESS_RESPONSE
            )
            assert load.call_count == 0
        assert await flow.find_match(final["id"], "start_time") is None
        await flow.call(HTTPMethod.POST, "schedule_matches")
        assert await flow.find_match(final["id"], "start_time") == planned
        assert (
            await flow.call(HTTPMethod.PUT, json=settings | {"margin_minutes": 12})
            == SUCCESS_RESPONSE
        )
        assert parse_time(await flow.find_match(final["id"], "start_time")) == parse_time(
            planned
        ) + timedelta(minutes=7)


@pytest.mark.asyncio(loop_scope="session")
async def test_only_active_membership_changes_rebuild_open_lineups(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with (
        api_tournament(auth_context) as first,
        api_tournament(auth_context, "Other") as other,
        api_tournament(auth_context, "Closed") as closed,
    ):
        participants = await first.add_teams("Alpha, Alice, Bob", "Bravo, Chris")
        team_id = participants["Alpha"]
        await other.join(team_id)
        await closed.join(team_id)
        await closed.call(HTTPMethod.POST, "change-status", {"status": "ARCHIVED"})
        players = {
            player["name"]: player["id"]
            for player in (await first.call(HTTPMethod.GET, "players"))["data"]["players"]
        }
        members = [{"player_id": players[name]} for name in ("Bob", "Alice")]

        async def edit(name: str) -> JsonDict:
            result = await first.call_shared(
                HTTPMethod.PUT, f"teams/{team_id}", {"name": name, "members": members}
            )
            return JsonDict(result["data"])

        with (
            patch.object(teams, "schedule_all_matches", wraps=schedule_all_matches) as schedule,
            patch.object(
                teams, "sql_replace_team_members", wraps=sql_replace_team_members
            ) as replace,
            patch.object(teams, "follow_rosters", wraps=follow_rosters) as follow,
        ):
            assert (await edit("Alpha"))["name"] == "Alpha"
            assert (await edit("Beta"))["name"] == "Beta"
            assert replace.call_count == 0
            members.append({"player_id": players["Chris"], "active": False})
            assert len((await edit("Beta"))["members"]) == 3
            assert replace.call_count == 1
            assert schedule.call_count == follow.call_count == 0
            members[0]["active"] = False
            assert (await edit("Gamma"))["name"] == "Gamma"
            assert follow.await_count == 1
            assert [call.args[1] for call in schedule.await_args_list] == [first.id, other.id]
        for flow, expected in [(other, ["Alice"]), (closed, ["Alice", "Bob"])]:
            roster = (await flow.call(HTTPMethod.GET, "players"))["data"]["players"]
            assert sorted(player["name"] for player in roster) == expected
