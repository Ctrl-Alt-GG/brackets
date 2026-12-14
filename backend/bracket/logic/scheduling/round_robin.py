from sqlalchemy.ext.asyncio import AsyncSession

from bracket.models.db.match import MatchCreateBody
from bracket.models.db.stage_tree import StageItemWithRounds
from bracket.models.db.tournament import Tournament
from bracket.sql.matches import sql_create_matches


def get_round_robin_combinations(team_count: int) -> list[list[tuple[int, int]]]:
    # Based on: https://en.wikipedia.org/wiki/Round-robin_tournament#Python
    # For an odd number of teams the extra position gives its opponent a bye.
    t = list(range(team_count + team_count % 2))
    matches = []
    for _ in range(len(t) - 1):
        matches.append([(t[i], t[-1 - i]) for i in range(len(t) // 2)])
        t.insert(1, t.pop())

    return matches


async def build_round_robin_stage_item(
    session: AsyncSession, tournament: Tournament, stage_item: StageItemWithRounds
) -> None:
    matches = get_round_robin_combinations(stage_item.team_count)

    suggestions: list[MatchCreateBody] = []
    for i, round_ in enumerate(stage_item.rounds):
        for team_1_id, team_2_id in matches[i]:
            if team_1_id < stage_item.team_count and team_2_id < stage_item.team_count:
                stage_item_1, stage_item_2 = (
                    stage_item.inputs[team_1_id],
                    stage_item.inputs[team_2_id],
                )

                match = MatchCreateBody(
                    round_id=round_.id,
                    stage_item_input1_id=stage_item_1.id,
                    stage_item_input1_winner_from_match_id=None,
                    stage_item_input2_id=stage_item_2.id,
                    stage_item_input2_winner_from_match_id=None,
                    duration_minutes=tournament.duration_minutes,
                    margin_minutes=tournament.margin_minutes,
                    custom_duration_minutes=None,
                    custom_margin_minutes=None,
                )
                suggestions.append(match)
    await sql_create_matches(session, tournament.id, suggestions)


def get_number_of_rounds_to_create_round_robin(team_count: int) -> int:
    if team_count < 1:
        return 0

    # concurrency = team_count // 2
    # number_of_games = (team_count - 1) * math.floor(team_count / 2)
    return team_count - 1 if team_count % 2 == 0 else team_count
