"""Matches played as series of games, scored per game, through the API as organizers use it."""

from http import HTTPMethod

import aiohttp
import pytest
from sqlalchemy import select

from bracket import orm
from bracket.database import session_scope
from bracket.utils.types import JsonDict
from tests.integration_tests.api.flows import TournamentFlow, api_tournament, names, result
from tests.integration_tests.api.shared import SUCCESS_RESPONSE, get_root_uvicorn_url
from tests.integration_tests.models import AuthContext


async def standings_of(flow: TournamentFlow, stage_item_id: int) -> dict[str, JsonDict]:
    """The standings of a stage item by team name."""
    standings = (await flow.call(HTTPMethod.GET, "standings"))["data"][str(stage_item_id)]
    inputs = {
        input_["id"]: input_["team"]["name"]
        for input_ in (await flow.stage_item(stage_item_id))["inputs"]
    }
    return {inputs[row["stage_item_input_id"]]: row for row in standings}


async def ordered_teams(flow: TournamentFlow, stage_item_id: int) -> list[str]:
    standings = (await flow.call(HTTPMethod.GET, "standings"))["data"][str(stage_item_id)]
    inputs = {
        input_["id"]: input_["team"]["name"]
        for input_ in (await flow.stage_item(stage_item_id))["inputs"]
    }
    return [inputs[row["stage_item_input_id"]] for row in standings]


@pytest.mark.asyncio(loop_scope="session")
async def test_a_best_of_three_ends_when_it_is_clinched(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("A", "B")
        group = await flow.add_stage_item(
            await flow.add_stage(), "ROUND_ROBIN", 2, "Group", best_of=3, scoring_mode="PER_GAME"
        )
        await flow.fill(group, *teams.values())
        await flow.activate()
        [[match]] = await flow.matches(group)

        first = await flow.game(match, 1, 13, 7, map_name="de_nuke")
        provisional = await flow.find_match(match["id"])
        second = await flow.game(match, 2, 13, 10)
        decided = await flow.find_match(match["id"])
        third = await flow.game(match, 3, 13, 5)
        direct = await flow.score(match, 2, 1)
        standings = await standings_of(flow, group)

    assert first["data"]["wins1"] == 1 and not first["data"]["decided"]
    # The match has no result until its series is decided.
    assert provisional["played"] is False and result(provisional) == (0, 0)
    assert [game["map_name"] for game in provisional["games"]] == ["de_nuke"]
    assert second["data"]["decided"] is True
    assert result(decided) == (2, 0) and decided["played"] is True
    assert third == {"detail": "The series was decided after game 2, so no further game counts."}
    assert direct == {
        "detail": "This match takes its result from its games. Enter its games, or award a "
        "walkover."
    }
    assert {name: row["wins"] for name, row in standings.items()} == {"A": 1, "B": 0}
    assert (standings["A"]["score_for"], standings["A"]["score_against"]) == (2, 0)
    assert standings["A"]["games_played"] == 2
    assert (standings["A"]["game_score_for"], standings["A"]["game_score_against"]) == (26, 17)


@pytest.mark.asyncio(loop_scope="session")
async def test_correcting_a_game_changes_round_difference_and_qualifying_order(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    """
    Every team wins one series 2-0 and loses the other, so all are level on points, on their
    matches against each other and on games won: the rounds of their games decide. A correction
    inside the same 2-0 changes who came second, after the knockout stage took its teams.
    """
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("A", "B", "C")
        group = await flow.add_stage_item(
            await flow.add_stage(), "ROUND_ROBIN", 3, "Group", best_of=3, scoring_mode="PER_GAME"
        )
        final = await flow.add_stage_item(await flow.add_stage(), "SINGLE_ELIMINATION", 2, "Final")
        await flow.fill(group, *teams.values())
        await flow.feed(final, group, 1, 2)
        await flow.activate()
        matches = [match for round_ in await flow.matches(group) for match in round_]

        async def play(team1: str, team2: str, *games: tuple[int, int]) -> JsonDict:
            match = next(match for match in matches if set(names(match)) == {team1, team2})
            flipped = names(match)[0] != team1
            for number, (score1, score2) in enumerate(games, start=1):
                response = await flow.game(
                    match, number, *((score2, score1) if flipped else (score1, score2))
                )
                assert "data" in response, response
            return match

        a_against_b = await play("A", "B", (13, 7), (13, 11))
        await play("B", "C", (13, 11), (13, 10))
        await play("C", "A", (13, 11), (13, 12))
        before = await ordered_teams(flow, group)
        await flow.activate()
        finalists = names((await flow.matches(final))[0][0])

        flipped = names(a_against_b)[0] != "A"
        correction = (9, 13) if flipped else (13, 9)
        preview = await flow.game(a_against_b, 1, *correction)
        await flow.game(a_against_b, 1, *correction, acknowledge=True)
        after = await ordered_teams(flow, group)
        standings = await standings_of(flow, group)
        finalists_after = names((await flow.matches(final))[0][0])

    assert before == ["A", "C", "B"]
    assert set(finalists) == {"A", "C"}
    [change] = preview["detail"]["impact"]["qualifiers"]
    assert (change["position"], change["team_before"], change["team_after"]) == (2, "C", "B")
    assert after == ["A", "B", "C"]
    assert {row["score_for"] - row["score_against"] for row in standings.values()} == {0}
    assert standings["A"]["game_score_for"] - standings["A"]["game_score_against"] == 3
    assert standings["B"]["game_score_for"] - standings["B"]["game_score_against"] == -1
    # The knockout stage keeps the teams it took. Going back and forth a stage moves them.
    assert finalists_after == finalists


@pytest.mark.asyncio(loop_scope="session")
async def test_a_knockout_series_advances_its_winner_once_and_its_decider_retracts_it(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("A", "B", "C", "D")
        bracket = await flow.add_stage_item(
            await flow.add_stage(),
            "SINGLE_ELIMINATION",
            4,
            "Bracket",
            best_of=3,
            scoring_mode="PER_GAME",
        )
        await flow.fill(bracket, *teams.values())
        await flow.activate()
        (semi1, _), _ = await flow.matches(bracket)

        tie = await flow.game(semi1, 1, 12, 12)
        await flow.game(semi1, 1, 13, 7)
        await flow.game(semi1, 2, 7, 13)
        await flow.game(semi1, 3, 13, 11)
        final_after_decider = (await flow.matches(bracket))[1][0]

        revision = await flow.revision(semi1)
        endpoint = f"matches/{semi1['id']}/games/3?expected_revision={revision}"
        preview = await flow.call(HTTPMethod.DELETE, endpoint)
        retracted = await flow.call(
            HTTPMethod.DELETE,
            f"{endpoint}&acknowledged_impact={preview['detail']['impact']['digest']}",
        )
        final_after_retraction = (await flow.matches(bracket))[1][0]
        semi_after_retraction = await flow.find_match(semi1["id"])

    assert tie == {
        "detail": "A knockout game needs a winner. Enter the score after overtime or the tiebreak."
    }
    assert names(final_after_decider)[0] == names(semi1)[0]
    # Taking back the decider takes the winner out of the final, which is shown first.
    [impacted] = preview["detail"]["impact"]["matches"]
    assert impacted["teams_before"][0] == names(semi1)[0]
    assert impacted["teams_after"][0] is None
    assert retracted["data"]["decided"] is False
    assert names(final_after_retraction)[0] is None
    assert [game["game_number"] for game in semi_after_retraction["games"]] == [1, 2]
    assert semi_after_retraction["played"] is False


@pytest.mark.asyncio(loop_scope="session")
async def test_a_correction_that_decides_the_series_sooner_voids_later_games(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("A", "B")
        group = await flow.add_stage_item(
            await flow.add_stage(), "ROUND_ROBIN", 2, "Group", best_of=3, scoring_mode="PER_GAME"
        )
        await flow.fill(group, *teams.values())
        await flow.activate()
        [[match]] = await flow.matches(group)
        await flow.game(match, 1, 13, 7)
        await flow.game(match, 2, 7, 13)
        await flow.game(match, 3, 13, 5)

        preview = await flow.game(match, 2, 13, 7)
        unchanged = await flow.find_match(match["id"])
        confirmed = await flow.game(match, 2, 13, 7, acknowledge=True)
        corrected = await flow.find_match(match["id"])

    assert preview["detail"]["code"] == "impact_not_acknowledged"
    assert [
        (game["game_number"], game["score1"], game["score2"])
        for game in preview["detail"]["impact"]["voided_games"]
    ] == [(3, 13, 5)]
    assert result(unchanged) == (2, 1) and len(unchanged["games"]) == 3
    assert confirmed["data"]["decided"] is True
    assert result(corrected) == (2, 0)
    assert [game["game_number"] for game in corrected["games"]] == [1, 2]


@pytest.mark.asyncio(loop_scope="session")
async def test_draws_in_group_series(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("A", "B", "C", "D")
        stage = await flow.add_stage()
        best_of_two = await flow.add_stage_item(
            stage, "ROUND_ROBIN", 2, "Two", best_of=2, scoring_mode="PER_GAME"
        )
        best_of_three = await flow.add_stage_item(
            stage, "ROUND_ROBIN", 2, "Three", best_of=3, scoring_mode="PER_GAME"
        )
        await flow.fill(best_of_two, teams["A"], teams["B"])
        await flow.fill(best_of_three, teams["C"], teams["D"])
        await flow.activate()
        [[split]] = await flow.matches(best_of_two)
        [[drawn]] = await flow.matches(best_of_three)

        await flow.game(split, 1, 13, 7)
        await flow.game(split, 2, 9, 13)
        await flow.game(drawn, 1, 13, 4)
        await flow.game(drawn, 2, 15, 15)
        open_after_two = await flow.find_match(drawn["id"])
        await flow.game(drawn, 3, 12, 12)

        split_after = await flow.find_match(split["id"])
        drawn_after = await flow.find_match(drawn["id"])
        two = await standings_of(flow, best_of_two)

    assert result(split_after) == (1, 1) and split_after["played"]
    assert (two["A"]["draws"], two["A"]["game_score_for"], two["A"]["game_score_against"]) == (
        1,
        22,
        20,
    )
    assert open_after_two["played"] is False
    assert result(drawn_after) == (1, 0)


@pytest.mark.asyncio(loop_scope="session")
async def test_walkovers_in_series_and_taking_them_back(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("A", "B")
        group = await flow.add_stage_item(
            await flow.add_stage(), "ROUND_ROBIN", 2, "Group", best_of=3, scoring_mode="PER_GAME"
        )
        await flow.fill(group, *teams.values())
        await flow.activate()
        [[match]] = await flow.matches(group)
        await flow.game(match, 1, 7, 13)

        too_many = await flow.score(match, 4, 0, intent="walkover")
        preview = await flow.score(match, 2, 1, intent="walkover")
        awarded = await flow.score(match, 2, 1, intent="walkover", acknowledge=True)
        award = await flow.find_match(match["id"])
        game_after_award = await flow.game(match, 1, 13, 7)
        taken_back = await flow.score(match, 0, 0)
        after = await flow.find_match(match["id"])
        replayed = await flow.game(match, 1, 13, 7)

    assert too_many == {
        "detail": "A walkover is a win in games: give the winner more games than the loser, "
        "and at most 3."
    }
    assert [game["game_number"] for game in preview["detail"]["impact"]["voided_games"]] == [1]
    assert awarded == SUCCESS_RESPONSE
    assert result(award) == (2, 1) and award["games"] == []
    assert game_after_award == {
        "detail": "This match was awarded as a walkover. Take the award back to enter its games."
    }
    assert taken_back == SUCCESS_RESPONSE
    assert after["played"] is False
    assert "data" in replayed


@pytest.mark.asyncio(loop_scope="session")
async def test_series_length_is_kept_once_play_starts(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("A", "B", "C", "D")
        group = await flow.add_stage_item(
            await flow.add_stage(), "ROUND_ROBIN", 4, "Group", best_of=3, scoring_mode="PER_GAME"
        )
        await flow.fill(group, *teams.values())
        await flow.activate()
        [[played, waiting], *_] = await flow.matches(group)

        async def set_length(match: JsonDict, best_of: int | None) -> JsonDict:
            return await flow.call(
                HTTPMethod.PUT,
                f"matches/{match['id']}/series",
                {"best_of": best_of, "expected_revision": await flow.revision(match)},
            )

        own = await set_length(waiting, 1)
        await flow.game(played, 1, 13, 7)
        frozen = await set_length(played, 5)
        stage_item = await flow.stage_item(group)
        await flow.call(
            HTTPMethod.PUT, f"stage_items/{group}", {"name": stage_item["name"], "best_of": 5}
        )
        played_after = await flow.find_match(played["id"])
        waiting_after = await flow.find_match(waiting["id"])
        others = [
            match
            for round_ in await flow.matches(group)
            for match in round_
            if match["id"] not in (played["id"], waiting["id"])
        ]

        revision = await flow.revision(played)
        await flow.call(
            HTTPMethod.DELETE, f"matches/{played['id']}/games/1?expected_revision={revision}"
        )
        released = await set_length(played, 5)

    assert own["data"]["best_of"] == 1 and own["data"]["best_of_source"] == "match"
    assert frozen == {
        "detail": "This match is being played as a best of 3, so its length stays. Take back "
        "its result and games, and retire its config, to change it."
    }
    assert played_after["frozen_best_of"] == 3
    assert waiting_after["best_of"] == 1
    assert all(match["best_of"] is None and match["frozen_best_of"] is None for match in others)
    assert released["data"]["best_of"] == 5 and released["data"]["best_of_source"] == "match"


@pytest.mark.asyncio(loop_scope="session")
async def test_a_series_is_scheduled_for_every_game_and_one_margin(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        await flow.call(
            HTTPMethod.PUT,
            "",
            {
                "name": "Flow tournament",
                "start_time": "2030-06-01T10:00:00Z",
                "dashboard_public": False,
                "dashboard_endpoint": None,
                "duration_minutes": 45,
                "margin_minutes": 10,
            },
        )
        teams = await flow.add_teams("A", "B", "C", "D")
        group = await flow.add_stage_item(
            await flow.add_stage(), "ROUND_ROBIN", 4, "Group", best_of=3, scoring_mode="PER_GAME"
        )
        await flow.fill(group, *teams.values())
        [first_round, second_round, _] = await flow.matches(group)
        custom = first_round[1]
        await flow.score(
            custom,
            0,
            0,
            custom_duration_minutes=90,
            expected_revision=await flow.revision(custom),
        )
        [first_round, second_round, _] = await flow.matches(group)

    assert {(match["duration_minutes"], match["margin_minutes"]) for match in first_round} == {
        (135, 10),
        (90, 10),
    }
    # The next round starts once the longest match of the first one has ended.
    assert second_round[0]["start_time"] == "2030-06-01T12:25:00Z"


@pytest.mark.asyncio(loop_scope="session")
async def test_edits_from_the_same_revision_cannot_overwrite_each_other(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("A", "B")
        group = await flow.add_stage_item(
            await flow.add_stage(), "ROUND_ROBIN", 2, "Group", best_of=3, scoring_mode="PER_GAME"
        )
        await flow.fill(group, *teams.values())
        await flow.activate()
        [[match]] = await flow.matches(group)
        revision = await flow.revision(match)
        endpoint = f"matches/{match['id']}/games/1"

        first = await flow.call(
            HTTPMethod.PUT, endpoint, {"score1": 13, "score2": 7, "expected_revision": revision}
        )
        competing = await flow.call(
            HTTPMethod.PUT, endpoint, {"score1": 7, "score2": 13, "expected_revision": revision}
        )
        # The first organizer's request is retried after its answer got lost.
        retried = await flow.call(
            HTTPMethod.PUT, endpoint, {"score1": 13, "score2": 7, "expected_revision": revision}
        )
        stored = await flow.find_match(match["id"])

    assert first["data"]["revision"] == revision + 1
    assert competing["detail"]["code"] == "stale_revision"
    assert competing["detail"]["revision"] == revision + 1
    assert retried["data"]["revision"] == revision + 1
    assert [(game["score1"], game["score2"]) for game in stored["games"]] == [(13, 7)]


@pytest.mark.asyncio(loop_scope="session")
async def test_scoring_stays_once_a_stage_item_is_played(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("A", "B")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 2, "Group")
        knockout = await flow.add_stage_item(await flow.add_stage(), "SINGLE_ELIMINATION", 2, "KO")
        await flow.fill(group, *teams.values())
        await flow.activate()

        switched = await flow.call(
            HTTPMethod.PUT, f"stage_items/{group}", {"name": "Group", "scoring_mode": "PER_GAME"}
        )
        await flow.call(
            HTTPMethod.PUT, f"stage_items/{group}", {"name": "Group", "scoring_mode": "DIRECT"}
        )
        [[match]] = await flow.matches(group)
        await flow.score(match, 16, 12)
        refused = await flow.call(
            HTTPMethod.PUT, f"stage_items/{group}", {"name": "Group", "scoring_mode": "PER_GAME"}
        )
        even = await flow.call(
            HTTPMethod.PUT, f"stage_items/{knockout}", {"name": "KO", "best_of": 2}
        )
        played = await flow.find_match(match["id"])

    assert switched == SUCCESS_RESPONSE
    assert refused == {
        "detail": "Scoring mode cannot be changed after matches have been played or prepared. "
        "Create a new stage item to use the other scoring mode."
    }
    assert even == {"detail": "A knockout series has an odd number of games"}
    # A score entered directly is kept as typed, and keeps the length it was played with.
    assert result(played) == (16, 12) and played["frozen_best_of"] == 1


@pytest.mark.asyncio(loop_scope="session")
async def test_consequences_that_changed_since_their_review_are_shown_again(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("A", "B", "C", "D")
        bracket = await flow.add_stage_item(
            await flow.add_stage(), "SINGLE_ELIMINATION", 4, "Bracket"
        )
        await flow.fill(bracket, *teams.values())
        await flow.activate()
        (semi1, semi2), _ = await flow.matches(bracket)
        await flow.score(semi1, 2, 0)
        await flow.score(semi2, 2, 0)
        final = (await flow.matches(bracket))[1][0]
        await flow.score(final, 3, 1)

        reviewed = await flow.score(semi1, 0, 2)
        # Meanwhile, another organizer corrects the final.
        await flow.score(final, 3, 2)
        outdated = await flow.score(
            semi1,
            0,
            2,
            acknowledged_impact=reviewed["detail"]["impact"]["digest"],
        )
        confirmed = await flow.score(
            semi1,
            0,
            2,
            acknowledged_impact=outdated["detail"]["impact"]["digest"],
        )

    assert reviewed["detail"]["impact"]["matches"][0]["stage_item_input2_score"] == 1
    assert outdated["detail"]["code"] == "impact_not_acknowledged"
    assert outdated["detail"]["impact"]["matches"][0]["stage_item_input2_score"] == 2
    assert outdated["detail"]["impact"]["digest"] != reviewed["detail"]["impact"]["digest"]
    assert confirmed == SUCCESS_RESPONSE


@pytest.mark.asyncio(loop_scope="session")
async def test_swap_between_namesakes_requires_exact_acknowledgement(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        await flow.add_teams("Echo", "Echo", "Echo", "Echo")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 2, "Group")
        final = await flow.add_stage_item(await flow.add_stage(), "SINGLE_ELIMINATION", 2, "Final")
        slot_ids = {slot["id"] for slot in (await flow.stage_item(group))["inputs"]}
        first, second = sorted(flow.team_ids - slot_ids)[:2]
        await flow.fill(group, first, second)
        await flow.feed(final, group, 1, 2)
        await flow.activate()
        [[match]] = await flow.matches(group)
        assert await flow.score(match, 1, 0) == SUCCESS_RESPONSE
        await flow.activate()
        before = await flow.stages()

        async def final_ids() -> list[int]:
            [[championship]] = await flow.matches(final)
            return [championship[f"stage_item_input{side}"]["team_id"] for side in (1, 2)]

        finalists = await final_ids()
        assert set(finalists) == {first, second}
        revision = await flow.revision(match)

        async def history() -> list[int]:
            async with session_scope(read_only=True) as session:
                return list(
                    await session.scalars(
                        select(orm.MatchResultChange.id)
                        .where(orm.MatchResultChange.match_id == match["id"])
                        .order_by(orm.MatchResultChange.id)
                    )
                )

        changes = await history()
        assert len(changes) == 1
        async with (
            aiohttp.ClientSession() as session,
            session.put(
                f"{get_root_uvicorn_url()}tournaments/{flow.id}/matches/{match['id']}",
                headers=auth_context.headers,
                json={
                    "expected_revision": revision,
                    "stage_item_input1_score": 0,
                    "stage_item_input2_score": 1,
                },
            ) as response,
        ):
            assert response.status == 409
            refusal = await response.json()
        assert refusal["detail"]["code"] == "impact_not_acknowledged"
        impact = refusal["detail"]["impact"]
        assert impact["qualifiers"] == [
            {
                "stage_item_id": final,
                "position": position,
                "team_before": "Echo",
                "team_after": "Echo",
                "team_before_id": old,
                "team_after_id": new,
            }
            for position, old, new in [(1, first, second), (2, second, first)]
        ]
        assert await flow.score(match, 0, 1, acknowledged_impact="old") == refusal
        assert await flow.stages() == before
        assert await history() == changes
        # The same two places change after a correction that preserves the order.
        assert await flow.score(match, 2, 0) == SUCCESS_RESPONSE
        stale = await flow.score(
            match, 0, 1, expected_revision=revision, acknowledged_impact=impact["digest"]
        )
        assert stale["detail"]["code"] == "stale_revision"
        renewed = await flow.score(match, 0, 1, acknowledged_impact=impact["digest"])
        digest = renewed["detail"]["impact"]["digest"]
        assert digest != impact["digest"]
        assert result(await flow.find_match(match["id"])) == (2, 0)
        assert await flow.score(match, 0, 1, acknowledged_impact=digest) == SUCCESS_RESPONSE
        assert await final_ids() == finalists
        assert len(await history()) == 3
        assert result(await flow.find_match(match["id"])) == (0, 1)
        await flow.activate("previous")
        await flow.activate()
        assert await final_ids() == list(reversed(finalists))


@pytest.mark.asyncio(loop_scope="session")
async def test_score_only_preserves_custom_timing_and_combined_writes_still_reset_it(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow:
        teams = await flow.add_teams("Red", "Blue")
        group = await flow.add_stage_item(await flow.add_stage(), "ROUND_ROBIN", 2, "Group")
        await flow.fill(group, *teams.values())
        await flow.activate()
        [[match]] = await flow.matches(group)
        revision = match["revision"]
        assert (
            await flow.score(match, 0, 0, custom_duration_minutes=18, custom_margin_minutes=6)
            == SUCCESS_RESPONSE
        )
        assert (
            await flow.score(match, 3, 1, score_only=True, expected_revision=revision)
            == SUCCESS_RESPONSE
        )
        saved = await flow.find_match(match["id"])
        assert (saved["custom_duration_minutes"], saved["custom_margin_minutes"]) == (18, 6)
        assert result(saved) == (3, 1)
        stale = await flow.score(match, 0, 0, expected_revision=revision)
        assert stale["detail"]["code"] == "stale_revision"
        assert (
            await flow.score(match, 3, 1, custom_duration_minutes=None, custom_margin_minutes=None)
            == SUCCESS_RESPONSE
        )
        reset = await flow.find_match(match["id"])
        assert (reset["custom_duration_minutes"], reset["custom_margin_minutes"]) == (None, None)
        assert result(reset) == (3, 1)
