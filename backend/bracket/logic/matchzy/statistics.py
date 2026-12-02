"""
Players' statistics of a tournament's games, as visitors see them: per game of a match, and in
total over the tournament.

Only the statistics of confirmed games in published rounds count. Players are shown under their
name in the directory, or the one the config listed them with once they left it. A player the
config didn't list is shown under the name the server wrote, unless that names no one (empty) or
is itself a Steam id or link: visitors see no Steam ids. Such players are left out of the totals,
which add up a player's games under their identity.

Averages are of totals, not of averages per game: a player's average damage is their damage over
the rounds of the games they played, so a long game counts for more.
"""

import re

from sqlalchemy.ext.asyncio import AsyncSession

from bracket.models.db.match import Match
from bracket.models.db.matchzy import (
    LeaderboardPlayer,
    MatchScoreboard,
    PlayerLeaderboard,
    ScoreboardGame,
    ScoreboardPlayer,
    ScoreboardSide,
)
from bracket.sql.matchzy import (
    PublishedRow,
    get_published_match_rows,
    get_published_player_totals,
)
from bracket.utils.id_types import TournamentId
from bracket.utils.steam import parse_steam_id

# Names the server wrote that show what no one should: an account id, or a link to one.
_IDENTIFYING = re.compile(r"\d{10,}|steamcommunity|\[U:\d+:\d+\]|STEAM_\d", re.IGNORECASE)
MAX_SHOWN_NAME = 64


def ratio(numerator: int, denominator: int, *, scale: int = 1, digits: int = 1) -> float | None:
    return round(scale * numerator / denominator, digits) if denominator else None


def shown_name(row: PublishedRow) -> str | None:
    """The name a row is shown under, or `None` for "Unmatched player"."""
    if row.current_name is not None:
        return row.current_name
    if row.issued_name is not None:
        return row.issued_name
    name = row.written_name.strip()
    if not name or _IDENTIFYING.search(name):
        return None
    try:
        parse_steam_id(name)
    except ValueError:
        return name[:MAX_SHOWN_NAME]
    return None


def _player(row: PublishedRow, rounds: int) -> ScoreboardPlayer:
    """A row as the scoreboard shows it: the counters it has columns for, and the averages."""
    counters = row.counters
    return ScoreboardPlayer.model_validate(
        counters
        | {
            "player_id": row.player_id,
            "name": shown_name(row),
            "adr": ratio(counters["damage"], rounds),
            "headshot_percentage": ratio(counters["head_shot_kills"], counters["kills"], scale=100),
        }
    )


async def get_match_scoreboard(
    session: AsyncSession, tournament_id: TournamentId, match: Match
) -> MatchScoreboard:
    """The match's confirmed games, with players' statistics by slot. `match` is published."""
    rows = await get_published_match_rows(session, tournament_id, match.id)
    games = []
    for game in match.games:
        rounds = game.score1 + game.score2
        game_rows = [row for row in rows if row.game_number == game.game_number]
        sides = [
            ScoreboardSide(
                slot=slot,
                players=[_player(row, rounds) for row in game_rows if row.slot == slot],
            )
            for slot in (1, 2, None)
        ]
        games.append(
            ScoreboardGame(
                game_number=game.game_number,
                map_name=game.map_name,
                score1=game.score1,
                score2=game.score2,
                has_stats=bool(game_rows),
                # Players of neither slot only appear when there are some.
                sides=[side for side in sides if side.slot is not None or side.players],
            )
        )
    return MatchScoreboard(match_id=match.id, games=games)


async def get_player_leaderboard(
    session: AsyncSession, tournament_id: TournamentId
) -> PlayerLeaderboard:
    """Every listed player's totals over the tournament's published games with statistics."""
    players = []
    for totals in await get_published_player_totals(session, tournament_id):
        counters = totals.counters
        players.append(
            LeaderboardPlayer.model_validate(
                counters
                | {
                    "player_id": totals.player_id,
                    "name": totals.name,
                    "team_id": totals.team_id,
                    "team_name": totals.team_name,
                    "games": totals.games,
                    "rounds": totals.rounds,
                    "kd": ratio(counters["kills"], counters["deaths"], digits=2),
                    "adr": ratio(totals.rated_damage, totals.rated_rounds),
                    "headshot_percentage": ratio(
                        counters["head_shot_kills"], counters["kills"], scale=100
                    ),
                    "clutch_wins": counters["v1_wins"] + counters["v2_wins"],
                }
            )
        )
    # Best average damage first; players whose average is undefined last, then by name.
    players.sort(key=lambda player: (player.adr is None, -(player.adr or 0), player.name.lower()))
    return PlayerLeaderboard(players=players)
