from bracket.logic.ranking.elimination import get_inputs_to_update_in_subsequent_elimination_rounds
from bracket.logic.results import MatchContext, ResultPlan, later_match_impacts, simulate
from bracket.logic.tournament_graph import TournamentGraph
from bracket.models.db.match import MatchWithDetailsDefinitive
from bracket.models.db.stage_tree import StageWithStageItems
from bracket.sql.matchzy import TournamentEvidence
from bracket.utils.id_types import (
    RoundId,
    TournamentId,
)
from tests.unit_tests.mocks import (
    get_2_definitive_and_2_tentative_matches_mock,
    get_one_round_with_two_definitive_matches,
    get_stage_item_inputs_mock,
    get_stage_item_mock,
    get_two_round_with_one_tentative_match_each,
)

# A match whose competitors change loses its result, which was between other teams.
RESULT_DISCARDED = {
    "stage_item_input1_score": 0,
    "stage_item_input2_score": 0,
    "scoreless_result": False,
}


def test_elimination_input_updates() -> None:
    tournament_id = TournamentId(-1)
    stage_item_inputs = get_stage_item_inputs_mock(tournament_id)
    matches = get_2_definitive_and_2_tentative_matches_mock(stage_item_inputs)
    rounds = [
        get_one_round_with_two_definitive_matches(matches[0], matches[1]),
        *get_two_round_with_one_tentative_match_each(matches[2], matches[3]),
    ]

    updates = get_inputs_to_update_in_subsequent_elimination_rounds(
        RoundId(-3),
        get_stage_item_mock(stage_item_inputs, rounds),
        {matches[0].id, matches[1].id},
    )

    assert updates == {
        matches[2].id: MatchWithDetailsDefinitive.model_validate(
            matches[2].model_dump()
            | {
                "stage_item_input1_id": stage_item_inputs[0].id,
                "stage_item_input2_id": stage_item_inputs[3].id,
                "stage_item_input1": stage_item_inputs[0],
                "stage_item_input2": stage_item_inputs[3],
                **RESULT_DISCARDED,
            }
        ),
        # Its second slot was fed by the match above, whose result is gone with its competitors.
        matches[3].id: matches[3].model_copy(
            update={
                "stage_item_input1_id": stage_item_inputs[3].id,
                "stage_item_input2_id": None,
                "stage_item_input1": stage_item_inputs[3],
                "stage_item_input2": None,
                **RESULT_DISCARDED,
            }
        ),
    }


def test_previewing_knockout_propagation_leaves_the_loaded_graph_unchanged() -> None:
    tournament_id = TournamentId(-1)
    slots = get_stage_item_inputs_mock(tournament_id)
    first, second, semi, final = get_2_definitive_and_2_tentative_matches_mock(slots)
    opening = get_one_round_with_two_definitive_matches(first, second)
    item = get_stage_item_mock(
        slots, [opening, *get_two_round_with_one_tentative_match_each(semi, final)]
    )
    stage = StageWithStageItems(
        id=item.stage_id,
        tournament_id=tournament_id,
        name="Cup",
        created=item.created,
        is_active=True,
        stage_items=[item],
    )
    context = MatchContext(TournamentGraph([stage]), item, opening, first, TournamentEvidence())
    before = stage.model_dump_json()
    plan = ResultPlan(games=[], result=(0, 1, False), entries=[])

    preview = simulate(context, plan)
    later_match_impacts(context, preview)

    expected = item.model_copy(deep=True)
    edited = expected.rounds[0].matches[0]
    edited.stage_item_input1_score = 0
    edited.stage_item_input2_score = 1
    assert preview.model_dump_json() == expected.model_dump_json()
    assert stage.model_dump_json() == before
