"""MatchZy through the API: settings, issued configs, server credentials and statistics files."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from http import HTTPMethod
from typing import Any

import aiohttp
import pytest
from pydantic import SecretStr
from sqlalchemy import delete, event, update

from bracket import orm
from bracket.config import config
from bracket.database import engine, session_scope
from bracket.utils.types import JsonDict
from tests.integration_tests.api.flows import TournamentFlow, api_tournament
from tests.integration_tests.api.shared import (
    SUCCESS_RESPONSE,
    get_root_uvicorn_url,
    send_auth_request,
)
from tests.integration_tests.models import AuthContext
from tests.integration_tests.sql import inserted_auth_context
from tests.matchzy_files import NATIVE_STEAM_IDS, native_export, player_row, stats_file

KEY_HEADER = "X-Bracket-Key"
SETTINGS = {"map_pool": ["de_nuke"], "players_per_team": 2, "wingman": True}


@pytest.fixture
def matchzy_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "matchzy_key_secret", SecretStr("matchzy-secret-for-tests-" * 2))


@dataclass
class Answer:
    status: int
    body: Any
    headers: dict[str, str]


async def request(
    method: HTTPMethod,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    form: aiohttp.FormData | None = None,
    body: JsonDict | None = None,
) -> Answer:
    async with (
        aiohttp.ClientSession() as session,
        session.request(
            str(method.value),
            get_root_uvicorn_url() + path,
            headers=headers or {},
            data=form,
            json=body,
        ) as response,
    ):
        text = await response.text()
        return Answer(response.status, json.loads(text) if text else None, dict(response.headers))


def file_form(content: bytes, **fields: str | int) -> aiohttp.FormData:
    form = aiohttp.FormData()
    form.add_field("file", content, filename="stats.csv", content_type="text/csv")
    for name, value in fields.items():
        form.add_field(name, str(value))
    return form


@dataclass
class Prepared:
    flow: TournamentFlow
    stage_item_id: int
    match: JsonDict
    teams: dict[str, int]

    async def call(
        self, method: HTTPMethod, endpoint: str, body: JsonDict | None = None
    ) -> JsonDict:
        return await self.flow.call(method, endpoint, body)

    @property
    def match_path(self) -> str:
        return f"matches/{self.match['id']}"

    async def preparation(self) -> JsonDict:
        return JsonDict((await self.call(HTTPMethod.GET, f"{self.match_path}/matchzy"))["data"])

    async def issue(self, *, replace: bool = False) -> JsonDict:
        digest = (await self.preparation())["digest"]
        return await self.call(
            HTTPMethod.POST,
            f"{self.match_path}/matchzy/runs",
            {"expected_digest": digest, "replace": replace},
        )

    async def command(self, run_id: int) -> JsonDict:
        return JsonDict(
            (await self.call(HTTPMethod.GET, f"{self.match_path}/matchzy/runs/{run_id}/command"))[
                "data"
            ]
        )

    async def server_key(self) -> str:
        return str((await self.call(HTTPMethod.GET, "matchzy/server_key"))["data"]["key"])

    async def load(self, run_id: int, token: str, tournament_id: int | None = None) -> Answer:
        return await request(
            HTTPMethod.GET,
            f"matchzy/tournaments/{tournament_id or self.flow.id}/runs/{run_id}/config",
            headers={KEY_HEADER: token},
        )

    async def upload(self, content: bytes, key: str) -> Answer:
        """A file sent the way a game server sends it."""
        return await request(
            HTTPMethod.POST,
            f"tournaments/{self.flow.id}/matchzy/stats",
            headers={KEY_HEADER: key},
            form=file_form(content),
        )

    async def confirm(
        self, game: int, score1: int, score2: int, content: bytes, **extra: str | int
    ) -> Answer:
        """Confirm a game's score with its statistics file, as an organizer."""
        return await request(
            HTTPMethod.POST,
            f"tournaments/{self.flow.id}/{self.match_path}/games/{game}/matchzy/confirm",
            headers=self.flow.auth_context.headers,
            form=file_form(
                content,
                score1=score1,
                score2=score2,
                expected_revision=await self.flow.revision(self.match),
                **extra,
            ),
        )

    async def remove_stats(self, game: int) -> Answer:
        revision = await self.flow.revision(self.match)
        return await request(
            HTTPMethod.DELETE,
            f"tournaments/{self.flow.id}/{self.match_path}/games/{game}/stats"
            f"?expected_revision={revision}",
            headers=self.flow.auth_context.headers,
        )

    async def games_with_stats(self) -> list[int] | None:
        """The match's games with statistics, confirmed or not: `None` without a config."""
        runs = (await self.call(HTTPMethod.GET, "workspace"))["data"]["matchzy"]["runs"]
        run = runs.get(str(self.match["id"]))
        return None if run is None else list(run["games_with_stats"])

    async def scoreboard(self) -> Answer:
        return await request(
            HTTPMethod.GET, f"tournaments/{self.flow.id}/{self.match_path}/scoreboard"
        )

    async def leaderboard(self) -> Answer:
        return await request(HTTPMethod.GET, f"tournaments/{self.flow.id}/player_stats")


async def set_steam_ids(flow: TournamentFlow, steam_ids: dict[str, str]) -> None:
    for player in (await flow.call_shared(HTTPMethod.GET, "players"))["data"]:
        if player["name"] in steam_ids and player["id"] in flow.player_ids:
            response = await flow.call_shared(
                HTTPMethod.PUT,
                f"players/{player['id']}",
                {"name": player["name"], "steam_id64": steam_ids[player["name"]]},
            )
            assert "data" in response, response


@asynccontextmanager
async def prepared_match(
    auth_context: AuthContext, *, best_of: int = 1, type_: str = "ROUND_ROBIN"
) -> AsyncIterator[Prepared]:
    """A per-game match between Alpha (A1, A2) and Bravo (B1, B2), with MatchZy enabled."""
    async with api_tournament(auth_context, "MatchZy cup") as flow:
        teams = await flow.add_teams("Alpha, A1, A2", "Bravo, B1, B2")
        stage_item = await flow.add_stage_item(
            await flow.add_stage(), type_, 2, "Group", best_of=best_of, scoring_mode="PER_GAME"
        )
        await flow.fill(stage_item, teams["Alpha"], teams["Bravo"])
        await flow.activate()
        enabled = await flow.call(
            HTTPMethod.PUT,
            "matchzy",
            SETTINGS | {"map_pool": ["de_nuke", "de_vertigo", "de_mirage"][:best_of]},
        )
        assert enabled["data"]["enabled"] is True, enabled
        if type_ == "SWISS":
            await flow.call(HTTPMethod.POST, "rounds", {"stage_item_id": stage_item})
            [round_] = (await flow.stage_item(stage_item))["rounds"]
            await flow.call(
                HTTPMethod.PUT, f"rounds/{round_['id']}", {"name": "R1", "is_draft": False}
            )
        [[match], *_] = await flow.matches(stage_item)
        yield Prepared(flow, stage_item, match, teams)


@pytest.mark.asyncio(loop_scope="session")
async def test_a_reviewed_config_is_issued_once_and_loaded_with_its_token(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext, matchzy_secret: None
) -> None:
    async with prepared_match(auth_context) as prepared:
        without_ids = await prepared.preparation()
        await set_steam_ids(prepared.flow, NATIVE_STEAM_IDS | {"B2": ""})
        missing_one = await prepared.preparation()
        await set_steam_ids(prepared.flow, NATIVE_STEAM_IDS)
        ready = await prepared.preparation()
        stale = await prepared.call(
            HTTPMethod.POST,
            f"{prepared.match_path}/matchzy/runs",
            {"expected_digest": "0" * 64},
        )
        issued = (await prepared.issue())["data"]
        repeated = (await prepared.issue())["data"]
        run_id = issued["run_id"]
        command = await prepared.command(run_id)
        loaded = await prepared.load(run_id, command["token"])
        downloaded = await request(
            HTTPMethod.GET,
            f"tournaments/{prepared.flow.id}/{prepared.match_path}/matchzy/runs/{run_id}/config",
            headers=prepared.flow.auth_context.headers,
        )
        upload_key_as_token = await prepared.load(run_id, await prepared.server_key())
        elsewhere = await prepared.load(
            run_id, command["token"], tournament_id=prepared.flow.id + 1
        )
        frozen = await prepared.flow.find_match(prepared.match["id"])

    assert [problem["code"] for problem in without_ids["problems"]] == [
        "too_few_players",
        "too_few_players",
    ]
    assert without_ids["digest"] is None
    assert [problem["code"] for problem in missing_one["problems"]] == ["too_few_players"]
    assert "B2" in next(
        notice["message"]
        for notice in missing_one["notices"]
        if notice["code"] == "missing_steam_ids"
    )
    assert ready["problems"] == [] and ready["digest"]
    assert [notice["code"] for notice in ready["notices"]] == ["maps_in_order"]
    assert [team["label"] for team in ready["teams"]] == ["Alpha", "Bravo"]
    assert stale["detail"]["code"] == "stale_preparation"
    assert repeated["run_id"] == run_id
    assert command["command"] == (
        f'matchzy_loadmatch_url "{command["url"]}" "{KEY_HEADER}" "{command["token"]}"'
    )
    assert command["url"].endswith(f"/matchzy/tournaments/{prepared.flow.id}/runs/{run_id}/config")

    assert loaded.status == 200
    assert loaded.headers["Cache-Control"] == "private, no-store"
    assert loaded.body == downloaded.body
    assert (
        downloaded.headers["Content-Disposition"] == f'attachment; filename="match_{run_id}.json"'
    )
    assert loaded.body == {
        "matchid": run_id,
        "team1": {
            "id": str(prepared.teams["Alpha"]),
            "name": "Alpha",
            "players": {NATIVE_STEAM_IDS["A1"]: "A1", NATIVE_STEAM_IDS["A2"]: "A2"},
        },
        "team2": {
            "id": str(prepared.teams["Bravo"]),
            "name": "Bravo",
            "players": {NATIVE_STEAM_IDS["B1"]: "B1", NATIVE_STEAM_IDS["B2"]: "B2"},
        },
        "num_maps": 1,
        "maplist": ["de_nuke"],
        "players_per_team": 2,
        "min_players_to_ready": 2,
        "wingman": True,
        "veto_first": "team1",
        "side_type": "standard",
        "clinch_series": True,
    }
    assert upload_key_as_token.status == 403
    assert elsewhere.status == 403
    # Issuing keeps the series length the config was issued with.
    assert frozen["frozen_best_of"] == 1


@pytest.mark.asyncio(loop_scope="session")
async def test_credentials_are_revoked_by_rotating_disabling_and_enabling_again(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext, matchzy_secret: None
) -> None:
    async with prepared_match(auth_context) as prepared:
        await set_steam_ids(prepared.flow, NATIVE_STEAM_IDS)
        run_id = (await prepared.issue())["data"]["run_id"]
        first = await prepared.command(run_id)
        first_key = await prepared.server_key()

        rotated = (await prepared.call(HTTPMethod.POST, "matchzy/server_key"))["data"]
        after_rotation = await prepared.load(run_id, first["token"])
        second = await prepared.command(run_id)
        loaded_after_rotation = await prepared.load(run_id, second["token"])
        old_key_upload = await prepared.upload(native_export(run_id), first_key)

        disabled = await prepared.call(HTTPMethod.DELETE, "matchzy")
        while_disabled = await prepared.load(run_id, second["token"])
        upload_while_disabled = await prepared.upload(native_export(run_id), rotated["key"])
        await prepared.call(HTTPMethod.PUT, "matchzy", SETTINGS)
        after_enabling = await prepared.load(run_id, second["token"])
        third = await prepared.command(run_id)
        loaded_again = await prepared.load(run_id, third["token"])

    assert rotated["key"] != first_key
    assert rotated["upload_url"].endswith(f"/tournaments/{prepared.flow.id}/matchzy/stats")
    assert after_rotation.status == 403
    assert loaded_after_rotation.status == 200
    assert old_key_upload.status == 403
    assert disabled == SUCCESS_RESPONSE
    assert while_disabled.status == 403
    assert upload_while_disabled.status == 403
    # Credentials from before disabling stay revoked.
    assert after_enabling.status == 403
    assert len({first["token"], second["token"], third["token"]}) == 3
    assert loaded_again.status == 200
    # Every refusal looks the same to a server.
    assert after_rotation.body == while_disabled.body == old_key_upload.body


@pytest.mark.asyncio(loop_scope="session")
async def test_a_changed_lineup_needs_an_explicit_new_config(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext, matchzy_secret: None
) -> None:
    async with prepared_match(auth_context) as prepared:
        await set_steam_ids(prepared.flow, NATIVE_STEAM_IDS)
        old = (await prepared.issue())["data"]
        old_token = (await prepared.command(old["run_id"]))["token"]
        key = await prepared.server_key()
        players = {
            player["name"]: player["id"]
            for player in (await prepared.flow.call_shared(HTTPMethod.GET, "players"))["data"]
            if player["id"] in prepared.flow.player_ids
        }
        await prepared.flow.call_shared(
            HTTPMethod.PUT,
            f"teams/{prepared.teams['Bravo']}",
            {
                "name": "Bravo",
                "members": [
                    {"player_id": players["B1"], "active": True},
                    {"player_id": players["B2"], "active": False},
                ],
            },
        )
        await prepared.flow.call_shared(
            HTTPMethod.PUT,
            f"players/{players['B2']}",
            {"name": "B2", "steam_id64": None},
        )
        new_player = await prepared.flow.call_shared(
            HTTPMethod.POST, "players", {"name": "B3", "steam_id64": "[U:1:39734365]"}
        )
        prepared.flow.player_ids.add(new_player["data"]["id"])
        await prepared.flow.call_shared(
            HTTPMethod.PUT,
            f"teams/{prepared.teams['Bravo']}",
            {
                "name": "Bravo",
                "members": [
                    {"player_id": players["B1"], "active": True},
                    {"player_id": players["B2"], "active": False},
                    {"player_id": new_player["data"]["id"], "active": True},
                ],
            },
        )
        received = await prepared.upload(native_export(old["run_id"]), key)
        changed = await prepared.preparation()
        refused = await prepared.issue()
        replaced = (await prepared.issue(replace=True))["data"]
        old_config = await prepared.load(old["run_id"], old_token)
        old_file = await prepared.upload(native_export(old["run_id"]), key)
        statistics = await prepared.games_with_stats()

    bravo = changed["teams"][1]
    assert bravo["reserves"] == ["B2"]
    assert {
        (change["name"], change["in_config"]) for change in changed["current_run"]["roster_changes"]
    } == {
        ("B2", True),
        ("B3", False),
    }
    assert received.status == 200
    assert refused["detail"]["code"] == "config_already_issued"
    assert replaced["run_id"] != old["run_id"]
    assert old_config.status == 403
    assert old_file.status == 409 and old_file.body["detail"]["code"] == "run_retired"
    # The statistics received for the old config went with it.
    assert statistics == []


@pytest.mark.asyncio(loop_scope="session")
async def test_statistics_from_a_server_are_kept_and_published_with_the_score(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext, matchzy_secret: None
) -> None:
    async with prepared_match(auth_context) as prepared:
        await set_steam_ids(prepared.flow, NATIVE_STEAM_IDS)
        run_id = (await prepared.issue())["data"]["run_id"]
        key = await prepared.server_key()
        token = (await prepared.command(run_id))["token"]

        received = await prepared.upload(native_export(run_id), key)
        repeated = await prepared.upload(native_export(run_id), key)
        different = await prepared.upload(
            native_export(run_id).replace(b",18,9,1874,", b",19,9,1874,"), key
        )
        with_session = await request(
            HTTPMethod.POST,
            f"tournaments/{prepared.flow.id}/matchzy/stats",
            headers=prepared.flow.auth_context.headers,
            form=file_form(native_export(run_id)),
        )
        waiting = await prepared.games_with_stats()
        before_confirming = await prepared.scoreboard()
        confirmed = await prepared.flow.game(prepared.match, 1, 13, 7, map_name="de_nuke")
        load_after_play = await prepared.load(run_id, token)
        scoreboard = await prepared.scoreboard()
        leaderboard = await prepared.leaderboard()
        details = await prepared.flow.call(HTTPMethod.GET, "details", anonymous=True)

        corrected = await prepared.flow.game(prepared.match, 1, 13, 9, map_name="de_nuke")
        rescored = await prepared.leaderboard()
        revision = await prepared.flow.revision(prepared.match)
        await prepared.call(
            HTTPMethod.DELETE, f"{prepared.match_path}/games/1?expected_revision={revision}"
        )
        taken_back = await prepared.scoreboard()
        kept = await prepared.games_with_stats()

    assert received.status == 200
    assert received.body["data"] == {"match_id": prepared.match["id"], "game_number": 1}
    assert repeated.status == 200
    assert different.status == 409 and different.body["detail"]["code"] == "stats_conflict"
    # Only game servers send files on their own, with the upload key.
    assert with_session.status == 403
    assert waiting == [1]
    assert before_confirming.body["data"]["games"] == []

    assert confirmed["data"]["decided"] is True
    assert confirmed["data"]["games"][0]["has_stats"] is True
    assert load_after_play.status == 403

    [game] = scoreboard.body["data"]["games"]
    assert (game["map_name"], game["score1"], game["score2"], game["has_stats"]) == (
        "de_nuke",
        13,
        7,
        True,
    )
    alpha, bravo = game["sides"]
    assert [player["name"] for player in alpha["players"]] == ["A1", "A2"]
    assert [player["name"] for player in bravo["players"]] == ["B1", "B2"]
    assert alpha["players"][0]["adr"] == 93.7
    assert alpha["players"][0]["headshot_percentage"] == 44.4

    by_name = {row["name"]: row for row in leaderboard.body["data"]["players"]}
    assert by_name["A1"]["team_name"] == "Alpha"
    assert (by_name["A1"]["games"], by_name["A1"]["rounds"], by_name["A1"]["kd"]) == (1, 20, 2.0)
    assert [row["name"] for row in leaderboard.body["data"]["players"]] == ["A1", "B1", "A2", "B2"]
    assert details["data"]["stages"][0]["stage_items"][0]["rounds"][0]["matches"][0]["games"][0][
        "has_stats"
    ]
    # Visitors never see a SteamID, as a value or as a key.
    for answer in (scoreboard.body, leaderboard.body, details):
        assert "765611980000000" not in json.dumps(answer)

    assert corrected["data"]["games"][0]["score2"] == 9
    # 1874 damage over 22 rounds instead of 20.
    assert {row["name"]: row["adr"] for row in rescored.body["data"]["players"]}["A1"] == 85.2
    # A game taken back hides its statistics, which stay for its score to be confirmed again.
    assert taken_back.body["data"]["games"] == []
    assert kept == [1]


@pytest.mark.asyncio(loop_scope="session")
async def test_a_confirmed_game_takes_statistics_from_organizers_only(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext, matchzy_secret: None
) -> None:
    async with prepared_match(auth_context, best_of=3) as prepared:
        await set_steam_ids(prepared.flow, NATIVE_STEAM_IDS)
        run_id = (await prepared.issue())["data"]["run_id"]
        key = await prepared.server_key()
        late_file = native_export(run_id, map_number=1)
        await prepared.flow.game(prepared.match, 1, 13, 7)
        await prepared.flow.game(prepared.match, 2, 13, 11)

        late = await prepared.upload(late_file, key)
        unpublished = await prepared.scoreboard()
        attached = await prepared.confirm(2, 13, 11, late_file)
        retried = await prepared.upload(late_file, key)
        after_decider = await prepared.upload(native_export(run_id, map_number=2), key)
        scoreboard = await prepared.scoreboard()
        removed = await prepared.remove_stats(2)
        sent_again = await prepared.upload(late_file, key)
        after_removal = await prepared.scoreboard()
        removed_again = await prepared.remove_stats(2)

    # Nothing a server sends is shown before an organizer confirms its game.
    assert late.status == 409 and late.body["detail"]["code"] == "game_confirmed"
    assert [game["has_stats"] for game in unpublished.body["data"]["games"]] == [False, False]
    # The organizer adds the file with the game's score, which stays as it was.
    assert attached.status == 200, attached.body
    assert [game["has_stats"] for game in attached.body["data"]["games"]] == [False, True]
    # A server that sends that very file again is told it is saved.
    assert retried.status == 200
    assert after_decider.status == 400
    assert after_decider.body == {
        "detail": "The series was decided after game 2, so game 3 doesn't count."
    }
    assert [game["has_stats"] for game in scoreboard.body["data"]["games"]] == [False, True]
    assert removed.status == 200
    assert [game["has_stats"] for game in removed.body["data"]["games"]] == [False, False]
    # Statistics an organizer removed from a confirmed game don't come back from a server.
    assert sent_again.status == 409 and sent_again.body["detail"]["code"] == "game_confirmed"
    assert [game["has_stats"] for game in after_removal.body["data"]["games"]] == [False, False]
    assert removed_again.body == {"detail": "Game 2 has no statistics."}


@pytest.mark.asyncio(loop_scope="session")
async def test_an_organizer_confirms_a_game_with_its_file_and_replaces_statistics_on_purpose(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext, matchzy_secret: None
) -> None:
    async with prepared_match(auth_context) as prepared:
        await set_steam_ids(prepared.flow, NATIVE_STEAM_IDS)
        run_id = (await prepared.issue())["data"]["run_id"]
        from_server = native_export(run_id)
        corrected_file = from_server.replace(b",18,9,1874,", b",19,9,1874,")
        assert (await prepared.upload(from_server, await prepared.server_key())).status == 200

        broken = await prepared.confirm(1, 13, 7, corrected_file.replace(b"1874", b"lots", 1))
        conflict = await prepared.confirm(1, 13, 7, corrected_file)
        unconfirmed = await prepared.flow.find_match(prepared.match["id"])
        replaced = await prepared.confirm(1, 13, 7, corrected_file, replace="true")
        repeated = await prepared.confirm(1, 13, 7, corrected_file)
        scoreboard = await prepared.scoreboard()

    assert broken.status == 400 and broken.body["detail"]["code"] == "invalid_stats_file"
    assert conflict.status == 409 and conflict.body["detail"]["code"] == "stats_conflict"
    # The score is saved with its file, or not at all.
    assert unconfirmed["games"] == []
    assert replaced.status == 200, replaced.body
    assert replaced.body["data"]["games"][0]["has_stats"] is True
    assert repeated.body["data"]["revision"] == replaced.body["data"]["revision"]
    [game] = scoreboard.body["data"]["games"]
    assert game["sides"][0]["players"][0]["kills"] == 19


@pytest.mark.asyncio(loop_scope="session")
async def test_a_correction_that_decides_a_series_sooner_drops_the_later_statistics(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext, matchzy_secret: None
) -> None:
    async with prepared_match(auth_context, best_of=3) as prepared:
        await set_steam_ids(prepared.flow, NATIVE_STEAM_IDS)
        run_id = (await prepared.issue())["data"]["run_id"]
        key = await prepared.server_key()
        await prepared.flow.game(prepared.match, 1, 13, 7)
        for map_number in (1, 2):
            assert (await prepared.upload(native_export(run_id, map_number), key)).status == 200
        await prepared.flow.game(prepared.match, 2, 7, 13)

        preview = await prepared.flow.game(prepared.match, 2, 13, 7)
        corrected = await prepared.flow.game(prepared.match, 2, 13, 7, acknowledge=True)
        kept = await prepared.games_with_stats()

    impact = preview["detail"]["impact"]
    assert (impact["voided_games"], impact["dropped_statistics"]) == ([], 1)
    assert corrected["data"]["decided"] is True
    assert [game["has_stats"] for game in corrected["data"]["games"]] == [False, True]
    assert kept == [2]


@pytest.mark.asyncio(loop_scope="session")
async def test_a_knockout_correction_lists_the_statistics_of_a_later_match(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext, matchzy_secret: None
) -> None:
    async with api_tournament(auth_context, "MatchZy knockout") as flow:
        teams = await flow.add_teams("Alpha, A1, A2", "Bravo, B1, B2", "Charlie", "Delta")
        knockout = await flow.add_stage_item(
            await flow.add_stage(), "SINGLE_ELIMINATION", 4, "Playoffs", scoring_mode="PER_GAME"
        )
        await flow.fill(knockout, teams["Alpha"], teams["Charlie"], teams["Bravo"], teams["Delta"])
        await flow.activate()
        await flow.call(HTTPMethod.PUT, "matchzy", SETTINGS)
        await set_steam_ids(flow, NATIVE_STEAM_IDS)
        [semi1, semi2], [final] = await flow.matches(knockout)
        # Alpha and Bravo win their semifinals, and meet in the final.
        await flow.game(semi1, 1, 13, 7)
        await flow.game(semi2, 1, 13, 7)
        final = await flow.find_match(final["id"])
        prepared = Prepared(flow, knockout, final, teams)
        run_id = (await prepared.issue())["data"]["run_id"]
        assert (
            await prepared.upload(native_export(run_id), await prepared.server_key())
        ).status == 200

        preview = await flow.game(semi1, 1, 7, 13)
        await flow.game(semi1, 1, 7, 13, acknowledge=True)
        afterwards = await prepared.games_with_stats()

    [impacted] = preview["detail"]["impact"]["matches"]
    assert impacted["match_id"] == final["id"]
    assert (impacted["run_id"], impacted["statistics"]) == (run_id, 1)
    assert (impacted["teams_before"], impacted["teams_after"]) == (
        ["Alpha", "Bravo"],
        ["Charlie", "Bravo"],
    )
    # The final's config went, with the statistics received for it.
    assert afterwards is None


@pytest.mark.asyncio(loop_scope="session")
async def test_a_walkover_takes_the_statistics_received_for_its_match(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext, matchzy_secret: None
) -> None:
    async with prepared_match(auth_context, best_of=3) as prepared:
        await set_steam_ids(prepared.flow, NATIVE_STEAM_IDS)
        run_id = (await prepared.issue())["data"]["run_id"]
        key = await prepared.server_key()
        await prepared.upload(native_export(run_id), key)

        preview = await prepared.flow.score(prepared.match, 2, 0, intent="walkover")
        awarded = await prepared.flow.score(
            prepared.match, 2, 0, intent="walkover", acknowledge=True
        )
        afterwards = await prepared.preparation()
        statistics = await prepared.games_with_stats()
        late = await prepared.upload(native_export(run_id, map_number=1), key)

    impact = preview["detail"]["impact"]
    assert (impact["retired_run_id"], impact["dropped_statistics"]) == (run_id, 1)
    assert awarded == SUCCESS_RESPONSE
    assert afterwards["current_run"] is None and statistics is None
    assert late.status == 409 and late.body["detail"]["code"] == "run_retired"


@pytest.mark.asyncio(loop_scope="session")
async def test_a_round_returned_to_draft_disappears_from_the_statistics(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext, matchzy_secret: None
) -> None:
    async with prepared_match(auth_context, type_="SWISS") as prepared:
        flow = prepared.flow
        await set_steam_ids(flow, NATIVE_STEAM_IDS)
        [round_] = (await flow.stage_item(prepared.stage_item_id))["rounds"]
        run_id = (await prepared.issue())["data"]["run_id"]
        content = native_export(run_id)
        confirmed = await request(
            HTTPMethod.POST,
            f"tournaments/{flow.id}/{prepared.match_path}/games/1/matchzy/confirm",
            headers=flow.auth_context.headers,
            form=file_form(
                content,
                score1=13,
                score2=7,
                expected_revision=await flow.revision(prepared.match),
            ),
        )
        published = await prepared.leaderboard()
        published_board = await prepared.scoreboard()
        await flow.call(HTTPMethod.PUT, f"rounds/{round_['id']}", {"name": "R1", "is_draft": True})
        withdrawn = await prepared.leaderboard()
        withdrawn_board = await prepared.scoreboard()

    assert confirmed.status == 200, confirmed.body
    assert len(published.body["data"]["players"]) == 4
    assert published_board.status == 200
    assert withdrawn.body["data"]["players"] == []
    assert withdrawn_board.status == 404
    assert withdrawn_board.body == {
        "detail": f"Could not find match with id {prepared.match['id']}"
    }


@pytest.mark.asyncio(loop_scope="session")
async def test_files_are_bounded_and_unknown_players_keep_their_team_only(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext, matchzy_secret: None
) -> None:
    async with prepared_match(auth_context) as prepared:
        await set_steam_ids(prepared.flow, NATIVE_STEAM_IDS)
        run_id = (await prepared.issue())["data"]["run_id"]
        key = await prepared.server_key()
        too_large = await prepared.upload(b"x" * (300 * 1024), key)
        broken = await prepared.upload(native_export(run_id).replace(b"1874", b"lots", 1), key)
        rows = [
            player_row(NATIVE_STEAM_IDS["A1"], "Alpha", "A1", kills=5),
            player_row("76561198000000099", "Bravo", "Sub", kills=2),
            player_row("76561198000000098", "Somebody", "76561198000000098", kills=1),
            player_row("0", "Bravo", "BOT Eli"),
        ]
        received = await prepared.upload(stats_file(run_id, 0, rows), key)
        confirmed = await prepared.flow.game(prepared.match, 1, 13, 7)
        scoreboard = await prepared.scoreboard()
        leaderboard = await prepared.leaderboard()

    assert too_large.status == 413 and too_large.body["detail"]["code"] == "file_too_large"
    assert broken.status == 400
    assert broken.body["detail"]["code"] == "invalid_stats_file"
    assert (broken.body["detail"]["row"], broken.body["detail"]["column"]) == (2, "damage")
    assert received.status == 200
    assert confirmed["data"]["games"][0]["has_stats"] is True
    [game] = scoreboard.body["data"]["games"]
    sides = {side["slot"]: [player["name"] for player in side["players"]] for side in game["sides"]}
    # The substitute keeps the team the server wrote; a name that is a SteamID isn't shown.
    assert sides == {1: ["A1"], 2: ["Sub"], None: [None]}
    assert [row["name"] for row in leaderboard.body["data"]["players"]] == ["A1"]


async def players_as_seen_by(auth_context: AuthContext) -> dict[str, JsonDict]:
    """The shared player directory as an organizer sees it, by name."""
    players = (await send_auth_request(HTTPMethod.GET, "players", auth_context))["data"]
    return {player["name"]: player for player in players}


def steam_id(player: JsonDict) -> tuple[bool, str | None]:
    return player["has_steam_id"], player["steam_id64"]


@pytest.mark.asyncio(loop_scope="session")
async def test_a_players_steam_id_goes_to_the_organizers_of_their_tournaments(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext
) -> None:
    async with api_tournament(auth_context) as flow, inserted_auth_context() as other_organizer:
        created = await flow.call_shared(
            HTTPMethod.POST,
            "players",
            {"name": "Gabe", "steam_id64": "https://steamcommunity.com/profiles/76561197960287930"},
        )
        flow.player_ids.add(created["data"]["id"])
        path = f"players/{created['data']['id']}"
        renamed = await flow.call_shared(HTTPMethod.PUT, path, {"name": "Gabe N"})
        duplicate = await flow.call_shared(
            HTTPMethod.POST, "players", {"name": "Copy", "steam_id64": "STEAM_0:0:11101"}
        )
        vanity = await flow.call_shared(
            HTTPMethod.POST,
            "players",
            {"name": "Vanity", "steam_id64": "https://steamcommunity.com/id/gaben"},
        )
        bulk = await flow.call_shared(
            HTTPMethod.POST,
            "players_multi",
            {"names": "Ann, Smith\t[U:1:22210]\nBob, 76561197960287931", "with_steam_ids": True},
        )
        bad_bulk = await flow.call_shared(
            HTTPMethod.POST,
            "players_multi",
            {"names": "Cid, 76561197960287932\nDee, nonsense", "with_steam_ids": True},
        )
        names_only = await flow.call_shared(
            HTTPMethod.POST, "players_multi", {"names": "Eve, the first"}
        )
        unlisted = await players_as_seen_by(auth_context)
        flow.player_ids.update(
            unlisted[name]["id"] for name in ("Ann, Smith", "Bob", "Eve, the first")
        )
        team = await flow.call_shared(
            HTTPMethod.POST,
            "teams",
            {
                "name": "Valve",
                "members": [
                    {"player_id": unlisted[name]["id"], "active": True}
                    for name in ("Gabe N", "Ann, Smith", "Bob")
                ],
            },
        )
        flow.team_ids.add(team["data"]["id"])
        await flow.join(team["data"]["id"])
        in_lineup = await players_as_seen_by(auth_context)
        elsewhere = await players_as_seen_by(other_organizer)
        blocked_unseen = await send_auth_request(
            HTTPMethod.PUT,
            path,
            other_organizer,
            json={"name": "Gabe N", "steam_id64": "STEAM_0:0:11102"},
        )
        replaced_by_owner = await flow.call_shared(
            HTTPMethod.PUT,
            path,
            {"name": "Gabe N", "steam_id64": "STEAM_0:0:11102"},
        )
        replaced = await players_as_seen_by(auth_context)
        cleared = await flow.call_shared(HTTPMethod.PUT, path, {"name": "Gabe N", "steam_id64": ""})

    # Gabe plays in none of the organizer's tournaments yet: they learn that he has a SteamID.
    assert steam_id(created["data"]) == (True, None)
    assert steam_id(renamed["data"]) == (True, None)
    assert duplicate == {"detail": "This SteamID belongs to another player"}
    assert "custom name" in vanity["detail"][0]["msg"]
    assert bulk == SUCCESS_RESPONSE
    assert bad_bulk["detail"][0]["msg"].startswith("Value error, Line 2:")
    assert "Cid" not in unlisted
    assert names_only == SUCCESS_RESPONSE
    assert steam_id(unlisted["Bob"]) == (True, None)
    # Once they play in it, its organizers see their SteamIDs, read from any form Steam shows.
    assert steam_id(in_lineup["Gabe N"]) == (True, "76561197960287930")
    assert steam_id(in_lineup["Ann, Smith"]) == (True, "76561197960287938")
    assert steam_id(in_lineup["Bob"]) == (True, "76561197960287931")
    assert steam_id(in_lineup["Eve, the first"]) == (False, None)
    # Other organizers only learn that Gabe has a SteamID and cannot overwrite it while Gabe plays
    # in an open tournament they do not organize.
    assert steam_id(elsewhere["Gabe N"]) == (True, None)
    assert blocked_unseen == {
        "detail": "You can only edit a player in open tournaments that you organize."
    }
    assert steam_id(replaced_by_owner["data"]) == (True, "76561197960287932")
    assert steam_id(replaced["Gabe N"]) == (True, "76561197960287932")
    assert steam_id(cleared["data"]) == (False, None)


@pytest.mark.asyncio(loop_scope="session")
async def test_a_new_stage_length_reaches_only_matches_not_played_or_prepared(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext, matchzy_secret: None
) -> None:
    async with api_tournament(auth_context, "Lengths") as flow:
        teams = await flow.add_teams("Alpha, A1, A2", "Bravo, B1, B2", "Charlie")
        group = await flow.add_stage_item(
            await flow.add_stage(), "ROUND_ROBIN", 3, "Group", best_of=3, scoring_mode="PER_GAME"
        )
        await flow.fill(group, *teams.values())
        await flow.activate()
        await flow.call(HTTPMethod.PUT, "matchzy", SETTINGS | {"map_pool": ["a", "b", "c"]})
        await set_steam_ids(flow, NATIVE_STEAM_IDS)
        matches = {
            frozenset(names_of(match)): match
            for round_ in await flow.matches(group)
            for match in round_
        }
        decided = matches[frozenset({"Alpha", "Charlie"})]
        prepared = Prepared(flow, group, matches[frozenset({"Alpha", "Bravo"})], teams)
        future = matches[frozenset({"Bravo", "Charlie"})]
        await flow.game(decided, 1, 13, 1)
        await flow.game(decided, 2, 13, 1)
        assert "data" in await prepared.issue()

        await flow.call(HTTPMethod.PUT, f"stage_items/{group}", {"name": "Group", "best_of": 5})
        after = {
            match_id: await flow.find_match(match_id)
            for match_id in (decided["id"], prepared.match["id"], future["id"])
        }

    assert after[decided["id"]]["frozen_best_of"] == 3
    assert after[prepared.match["id"]]["frozen_best_of"] == 3
    assert after[future["id"]]["frozen_best_of"] is None
    # Durations follow: 30 minutes a game, as many games as the series is long.
    assert [after[match_id]["duration_minutes"] for match_id in after] == [90, 90, 150]


def names_of(match: JsonDict) -> list[str | None]:
    return [
        ((match[slot] or {}).get("team") or {}).get("name")
        for slot in ("stage_item_input1", "stage_item_input2")
    ]


@pytest.mark.asyncio(loop_scope="session")
async def test_a_venue_full_of_readers_shares_one_leaderboard(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext, matchzy_secret: None
) -> None:
    """500 reads from one address within seconds: all answered, from one aggregate per revision."""
    async with prepared_match(auth_context) as prepared:
        await set_steam_ids(prepared.flow, NATIVE_STEAM_IDS)
        run_id = (await prepared.issue())["data"]["run_id"]
        await prepared.upload(native_export(run_id), await prepared.server_key())
        await prepared.flow.game(prepared.match, 1, 13, 7)

        aggregates = 0

        def count(_conn: object, _cursor: object, statement: str, *_: object) -> None:
            nonlocal aggregates
            if "matchzy_player_stats" in statement and "GROUP BY" in statement:
                aggregates += 1

        event.listen(engine.sync_engine, "before_cursor_execute", count)
        try:
            semaphore = asyncio.Semaphore(50)
            url = f"{get_root_uvicorn_url()}tournaments/{prepared.flow.id}/player_stats"
            async with aiohttp.ClientSession() as session:

                async def read() -> int:
                    async with semaphore, session.get(url) as response:
                        await response.read()
                        return response.status

                statuses = await asyncio.gather(*(read() for _ in range(500)))
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", count)

    assert statuses.count(200) == 500
    assert aggregates == 1


@pytest.mark.asyncio(loop_scope="session")
async def test_loading_a_config_only_reads_the_issued_match_and_refuses_any_result(
    startup_and_shutdown_uvicorn_server: None, auth_context: AuthContext, matchzy_secret: None
) -> None:
    async with prepared_match(auth_context, best_of=3) as prepared:
        await set_steam_ids(prepared.flow, NATIVE_STEAM_IDS)
        run_id = (await prepared.issue())["data"]["run_id"]
        key = (await prepared.command(run_id))["token"]
        queries: list[str] = []

        def capture(_conn: object, _cursor: object, statement: str, *_: object) -> None:
            queries.append(statement)

        event.listen(engine.sync_engine, "before_cursor_execute", capture)
        try:
            assert (await prepared.load(run_id, key)).status == 200
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", capture)
        assert not any("FROM stages" in sql or "GROUP BY" in sql for sql in queries)

        denied = await prepared.load(run_id, "wrong")
        assert denied.status == 403
        for first, second, drawn in [(0, 0, True), (1, 0, False), (0, 1, False), (0, 0, False)]:
            async with session_scope() as session:
                await session.execute(
                    update(orm.Match)
                    .where(orm.Match.id == prepared.match["id"])
                    .values(
                        stage_item_input1_score=first,
                        stage_item_input2_score=second,
                        scoreless_result=drawn,
                    )
                )
            loaded = await prepared.load(run_id, key)
            if first or second or drawn:
                assert (loaded.status, loaded.body) == (denied.status, denied.body)
            else:
                assert loaded.status == 200

        await prepared.call(HTTPMethod.POST, "change-status", {"status": "ARCHIVED"})
        assert (await prepared.load(run_id, key)).status == 403
        await prepared.call(HTTPMethod.POST, "change-status", {"status": "OPEN"})
        assert (await prepared.load(run_id, key)).status == 200

        game = await prepared.flow.game(prepared.match, 1, 13, 9)
        assert game["data"]["decided"] is False
        assert (await prepared.load(run_id, key)).status == 403

        async with session_scope() as session:
            await session.execute(delete(orm.Match).where(orm.Match.id == prepared.match["id"]))
        deleted = await prepared.load(run_id, key)
        assert (deleted.status, deleted.body) == (denied.status, denied.body)
