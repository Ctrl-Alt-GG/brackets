"""
Series rules. The cases of `outcome_after_game` are MatchZy's own (`SeriesLogicTests.cs` at
a13ba57), so that a series ends in Bracket when it ends on the game server.
"""

import json
from hashlib import sha256
from itertools import product
from pathlib import Path
from typing import NamedTuple

import pytest

from bracket.logic.series import (
    SeriesOutcome,
    outcome_after_game,
    tally_series,
    walkover_is_valid,
)


class GameScore(NamedTuple):
    score1: int
    score2: int


CONTINUE, TEAM1, TEAM2, DRAW = (
    SeriesOutcome.CONTINUE,
    SeriesOutcome.TEAM1,
    SeriesOutcome.TEAM2,
    SeriesOutcome.DRAW,
)


@pytest.mark.parametrize(
    ("best_of", "played", "wins1", "wins2", "expected"),
    [
        # Best of one, also when its game is drawn.
        (1, 1, 1, 0, TEAM1),
        (1, 1, 0, 1, TEAM2),
        (1, 1, 0, 0, DRAW),
        # Best of three.
        (3, 1, 1, 0, CONTINUE),
        (3, 2, 2, 0, TEAM1),
        (3, 2, 1, 1, CONTINUE),
        (3, 3, 2, 1, TEAM1),
        (3, 3, 1, 2, TEAM2),
        # Game 2 drawn: 1-0 with one game left is still open.
        (3, 2, 1, 0, CONTINUE),
        # Game 2 drawn, game 3 won: 1-0 after every game.
        (3, 3, 1, 0, TEAM1),
        (3, 3, 1, 1, DRAW),
        (3, 3, 0, 0, DRAW),
        # Best of five.
        (5, 3, 3, 0, TEAM1),
        (5, 4, 3, 1, TEAM1),
        (5, 4, 2, 2, CONTINUE),
        (5, 3, 2, 1, CONTINUE),
        (5, 4, 2, 1, CONTINUE),
        (5, 4, 3, 0, TEAM1),
        # Best of two: one game each is a draw.
        (2, 1, 1, 0, CONTINUE),
        (2, 2, 1, 1, DRAW),
        (2, 2, 2, 0, TEAM1),
        # The longest series: a lead clinches only when it exceeds the games left.
        (9, 5, 5, 0, TEAM1),
        (9, 6, 4, 2, CONTINUE),
        (9, 8, 5, 3, TEAM1),
        (9, 9, 4, 4, DRAW),
    ],
)
def test_outcome_after_game(
    best_of: int, played: int, wins1: int, wins2: int, expected: SeriesOutcome
) -> None:
    assert outcome_after_game(best_of, played, wins1, wins2) is expected


def test_a_series_counts_games_until_it_is_decided() -> None:
    games = [GameScore(13, 7), GameScore(13, 10), GameScore(5, 13)]

    tally = tally_series(3, games)

    assert (tally.wins1, tally.wins2, tally.games_counted) == (2, 0, 2)
    assert tally.outcome is TEAM1
    assert tally.result == (2, 0, False)


def test_a_drawn_game_uses_up_a_game_of_the_series() -> None:
    tally = tally_series(3, [GameScore(13, 7), GameScore(15, 15), GameScore(12, 12)])

    assert tally.outcome is TEAM1
    assert tally.result == (1, 0, False)


def test_a_series_of_drawn_games_is_a_played_goalless_draw() -> None:
    tally = tally_series(1, [GameScore(12, 12)])

    assert tally.outcome is DRAW
    assert tally.result == (0, 0, True)


def test_a_series_that_goes_on_has_no_result_yet() -> None:
    tally = tally_series(3, [GameScore(13, 7)])

    assert not tally.decided
    assert (tally.wins1, tally.wins2) == (1, 0)
    assert tally.result == (0, 0, False)


@pytest.mark.parametrize(
    ("best_of", "winner", "loser", "valid"),
    [(1, 1, 0, True), (3, 2, 1, True), (3, 2, 0, True), (3, 1, 1, False), (3, 4, 0, False)],
)
def test_a_walkover_names_a_winner_within_the_series(
    best_of: int, winner: int, loser: int, valid: bool
) -> None:
    assert walkover_is_valid(best_of, winner, loser) is valid


def test_all_series_histories_match_the_browser() -> None:
    """The same ordered histories and digest as matches.test.ts, including games after a clinch."""
    fixture = json.loads((Path(__file__).parents[3] / "test-data/series.json").read_text())
    games = [GameScore(**game) for game in fixture["games"]]
    digest = sha256()
    histories = 0
    for best_of in range(1, fixture["maxBestOf"] + 1):
        for length in range(best_of + 1):
            for history in product(games, repeat=length):
                tally = tally_series(best_of, history)
                digest.update(bytes([tally.wins1, tally.wins2, tally.games_counted, tally.decided]))
                histories += 1
    assert histories == fixture["histories"]
    assert digest.hexdigest() == fixture["sha256"]
