"""
Series: matches played as a number of games, whose result is the number of games each team won.

The rules are MatchZy's (`SeriesLogic.cs`), so that a series ends in Bracket when it ends on the
game server. A drawn game counts for neither team but uses up one of the games, and a team that
leads by more games than are left has won. After the last game, the team with more wins has won,
and equal wins are a draw.

This module only computes. The commands that store games are in `bracket.logic.results`.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import auto
from typing import Protocol

from bracket.utils.types import EnumAutoStr


class SeriesOutcome(EnumAutoStr):
    CONTINUE = auto()
    TEAM1 = auto()
    TEAM2 = auto()
    DRAW = auto()


class Scored(Protocol):
    """A game's final score, for the team of the match's first slot and that of its second."""

    @property
    def score1(self) -> int: ...

    @property
    def score2(self) -> int: ...


def outcome_after_game(best_of: int, games_played: int, wins1: int, wins2: int) -> SeriesOutcome:
    """Whether the series goes on after `games_played` games, or who has won it."""
    remaining = best_of - games_played
    lead = wins1 - wins2
    leader = (
        SeriesOutcome.TEAM1 if lead > 0 else SeriesOutcome.TEAM2 if lead < 0 else SeriesOutcome.DRAW
    )
    if remaining <= 0 or abs(lead) > remaining:
        return leader
    return SeriesOutcome.CONTINUE


@dataclass(frozen=True, slots=True)
class SeriesTally:
    """Where a series stands after the games that count."""

    best_of: int
    wins1: int = 0
    wins2: int = 0
    # The games that count: those up to and including the one that decided the series.
    games_counted: int = 0
    outcome: SeriesOutcome = SeriesOutcome.CONTINUE

    @property
    def decided(self) -> bool:
        return self.outcome is not SeriesOutcome.CONTINUE

    @property
    def result(self) -> tuple[int, int, bool]:
        """
        The match's stored result: games won by each team and whether a 0-0 was played, as
        `scoreless_result` records. A series that is still going has no result yet.
        """
        if not self.decided:
            return 0, 0, False
        return self.wins1, self.wins2, self.wins1 == self.wins2 == 0


def tally_series(best_of: int, games: Iterable[Scored]) -> SeriesTally:
    """
    Count the games in order until the series is decided. Games after the deciding one don't count:
    `games_counted` tells how many did.
    """
    tally = SeriesTally(best_of=best_of)
    for game in games:
        if tally.decided:
            break
        wins1 = tally.wins1 + (game.score1 > game.score2)
        wins2 = tally.wins2 + (game.score2 > game.score1)
        games_counted = tally.games_counted + 1
        tally = SeriesTally(
            best_of=best_of,
            wins1=wins1,
            wins2=wins2,
            games_counted=games_counted,
            outcome=outcome_after_game(best_of, games_counted, wins1, wins2),
        )
    return tally


def walkover_is_valid(best_of: int, winner_score: int, loser_score: int) -> bool:
    """
    Whether an awarded result, in games won, names a winner and fits the series: the winner has
    more games than the loser, and neither more than the series has.
    """
    return loser_score < winner_score <= best_of
