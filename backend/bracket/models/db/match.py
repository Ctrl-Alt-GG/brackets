from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    StringConstraints,
    TypeAdapter,
    computed_field,
    field_validator,
    model_validator,
)

from bracket.models.db.shared import BaseModelORM, RequestModel
from bracket.models.db.stage_item_inputs import StageItemInput
from bracket.models.enums import ResultChange
from bracket.utils.i18n import gettext
from bracket.utils.id_types import MatchId, RoundId, StageItemInputId
from bracket.utils.pydantic import validate_single_line_text
from bracket.utils.types import UtcDatetime

# The longest series a match can be.
MAX_BEST_OF = 9
# The highest score of one game: far above a map's rounds, and still a number organizers can type.
MAX_GAME_SCORE = 1000

# A game's map as the organizer names it, such as "de_nuke".
MapName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
    AfterValidator(validate_single_line_text),
]
# Why an organizer corrected a result, kept with the correction.
CorrectionReason = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
    AfterValidator(validate_single_line_text),
]
SeriesLength = Annotated[int, Field(ge=1, le=MAX_BEST_OF)]


class MatchGame(BaseModelORM):
    """A confirmed game of a series, scored against the match's slots in their order."""

    game_number: int
    score1: int
    score2: int
    map_name: str | None = None
    # Whether players' statistics of the game are published with it.
    has_stats: bool = False


class MatchBaseInsertable(BaseModelORM):
    created: UtcDatetime
    start_time: UtcDatetime | None = None
    duration_minutes: int
    margin_minutes: int
    custom_duration_minutes: int | None = None
    custom_margin_minutes: int | None = None
    round_id: RoundId
    stage_item_input1_score: int
    stage_item_input2_score: int
    # Scores are the result, and an unplayed match reads 0-0. This marks a 0-0 that was played.
    # Matches scored per game have the games each team won.
    scoreless_result: bool = False
    # The match's own series length, instead of its stage item's.
    best_of: SeriesLength | None = None
    # The series length the match is played with, kept once play has started.
    frozen_best_of: SeriesLength | None = None
    # Counts the changes to the match's result. Commands that change it compare it, so that two
    # organizers' edits from the same state can't overwrite each other unseen.
    revision: int = 0

    @property
    def end_time(self) -> datetime:
        assert self.start_time
        return self.start_time + timedelta(minutes=self.duration_minutes + self.margin_minutes)

    def series_length(self, stage_item_best_of: int) -> int:
        """The number of games the match is played with: see `SeriesLengthSource`."""
        return self.frozen_best_of or self.best_of or stage_item_best_of

    @computed_field  # type: ignore[prop-decorator]
    @property
    def played(self) -> bool:
        """Whether the match has a result."""
        return is_played(self)


def is_played(match: MatchBaseInsertable) -> bool:
    return (
        match.stage_item_input1_score != 0
        or match.stage_item_input2_score != 0
        or match.scoreless_result
    )


class MatchInsertable(MatchBaseInsertable):
    stage_item_input1_id: StageItemInputId | None = None
    stage_item_input2_id: StageItemInputId | None = None
    stage_item_input1_winner_from_match_id: MatchId | None = None
    stage_item_input2_winner_from_match_id: MatchId | None = None


class Match(MatchInsertable):
    id: MatchId
    stage_item_input1: StageItemInput | None = None
    stage_item_input2: StageItemInput | None = None
    # Its confirmed games in order, when it is played as a series scored per game.
    games: list[MatchGame] = Field(default_factory=list)

    def get_winner(self) -> StageItemInput | None:
        if self.stage_item_input1_score > self.stage_item_input2_score:
            return self.stage_item_input1
        if self.stage_item_input1_score < self.stage_item_input2_score:
            return self.stage_item_input2

        return None


def _check_slots_match_ids(match: Match) -> None:
    """A loaded slot is the one its id names, and an id without a slot has none."""
    for position, input_id, input_ in (
        (1, match.stage_item_input1_id, match.stage_item_input1),
        (2, match.stage_item_input2_id, match.stage_item_input2),
    ):
        if (input_.id if input_ is not None else None) != input_id:
            raise ValueError(
                f"stage_item_input{position} doesn't match stage_item_input{position}_id"
            )


class MatchWithDetails(Match):
    """
    A match with its slots loaded, of which at most one is known yet: a knockout match that waits
    for the winner of an earlier match.
    """

    @model_validator(mode="after")
    def at_most_one_slot(self) -> Self:
        _check_slots_match_ids(self)
        if self.stage_item_input1 is not None and self.stage_item_input2 is not None:
            raise ValueError("A match with both slots known is a MatchWithDetailsDefinitive")
        return self


class MatchWithDetailsDefinitive(Match):
    """
    A match with both of its slots known. Those can still be slots that wait for a team to
    advance from an earlier stage.
    """

    stage_item_input1_id: StageItemInputId
    stage_item_input2_id: StageItemInputId
    stage_item_input1: StageItemInput
    stage_item_input2: StageItemInput

    @model_validator(mode="after")
    def slots_match_ids(self) -> Self:
        _check_slots_match_ids(self)
        return self

    @property
    def stage_item_inputs(self) -> list[StageItemInput]:
        return [self.stage_item_input1, self.stage_item_input2]

    @property
    def stage_item_input_ids(self) -> list[StageItemInputId]:
        return [self.stage_item_input1_id, self.stage_item_input2_id]


MatchWithSlots = MatchWithDetailsDefinitive | MatchWithDetails
_match_with_slots: TypeAdapter[MatchWithSlots] = TypeAdapter(MatchWithSlots)


def with_slots(
    match: Match,
    stage_item_input1: StageItemInput | None,
    stage_item_input2: StageItemInput | None,
    **changes: Any,
) -> MatchWithSlots:
    """
    The match with these slots, and any other `changes`, as the variant the slots make it.

    Filling or clearing a slot can turn one variant into the other. Every such change goes through
    here, so that the result is validated like a match loaded from the database.
    """
    return _match_with_slots.validate_python(
        match.model_dump()
        | {
            "stage_item_input1_id": stage_item_input1.id if stage_item_input1 else None,
            "stage_item_input2_id": stage_item_input2.id if stage_item_input2 else None,
            "stage_item_input1": stage_item_input1,
            "stage_item_input2": stage_item_input2,
        }
        | changes
    )


# Far above any real score, and far below what the database column holds.
MAX_SCORE = 100_000
# A day: longer than any match or break.
MAX_MINUTES = 24 * 60


class MatchBody(RequestModel):
    # Score editors leave timing untouched. Legacy combined writes can still reset it with null.
    score_only: bool = False
    stage_item_input1_score: int = Field(default=0, ge=0, le=MAX_SCORE)
    stage_item_input2_score: int = Field(default=0, ge=0, le=MAX_SCORE)
    # Saving 0-0 normally means "not played yet". Set this to record a match that ended 0-0.
    scoreless_result: bool = False
    custom_duration_minutes: int | None = Field(default=None, ge=1, le=MAX_MINUTES)
    custom_margin_minutes: int | None = Field(default=None, ge=0, le=MAX_MINUTES)
    # A match scored per game takes its result from its games. Its score can only be set as an
    # awarded walkover, in games won, and the award taken back with 0-0.
    intent: Literal["result", "walkover"] = "result"
    # The match's revision this edit was made from.
    expected_revision: int
    # The digest of the consequences the organizer agreed to: see `CorrectionImpact`.
    acknowledged_impact: str | None = None
    reason: CorrectionReason | None = None

    @model_validator(mode="after")
    def normalize_scoreless_result(self) -> Self:
        if self.stage_item_input1_score or self.stage_item_input2_score:
            self.scoreless_result = False
        return self

    @property
    def has_result(self) -> bool:
        return bool(
            self.stage_item_input1_score or self.stage_item_input2_score or self.scoreless_result
        )


class MatchGameBody(RequestModel):
    """A game's final score, for the match's first slot and its second."""

    score1: int = Field(ge=0, le=MAX_GAME_SCORE)
    score2: int = Field(ge=0, le=MAX_GAME_SCORE)
    map_name: MapName | None = None
    # The match's revision this edit was made from.
    expected_revision: int
    # The digest of the consequences the organizer agreed to: see `CorrectionImpact`.
    acknowledged_impact: str | None = None
    reason: CorrectionReason | None = None


class MatchSeriesBody(RequestModel):
    """The match's own series length, or `None` to play its stage item's."""

    best_of: SeriesLength | None
    expected_revision: int


class ScheduleDelayBody(RequestModel):
    minutes: int = Field(ge=-MAX_MINUTES, le=MAX_MINUTES)

    @field_validator("minutes")
    @classmethod
    def minutes_move_something(cls, value: int) -> int:
        if value == 0:
            raise ValueError(gettext("Enter how many minutes to move the schedule by"))
        return value


class MatchCreateBodyFrontend(RequestModel):
    round_id: RoundId
    stage_item_input1_id: StageItemInputId | None = None
    stage_item_input2_id: StageItemInputId | None = None
    stage_item_input1_winner_from_match_id: MatchId | None = None
    stage_item_input2_winner_from_match_id: MatchId | None = None


class MatchCreateBody(MatchCreateBodyFrontend):
    duration_minutes: int
    margin_minutes: int
    custom_duration_minutes: int | None = None
    custom_margin_minutes: int | None = None


class MatchTiming(BaseModel):
    match_id: MatchId
    start_time: UtcDatetime
    duration_minutes: int
    margin_minutes: int


class MatchResultChangeRecord(BaseModelORM):
    """An audit entry recording a change to a match's official result."""

    id: int
    match_id: MatchId
    game_number: int | None = None
    change: ResultChange
    reason: str | None = None
    user_name: str | None = None
    created: UtcDatetime
    before_score1: int | None = None
    before_score2: int | None = None
    before_map_name: str | None = None
    after_score1: int | None = None
    after_score2: int | None = None
    after_map_name: str | None = None


class SwissPairSwapBody(RequestModel):
    """Swap two teams between two matches in a draft Swiss round."""

    match1_id: MatchId
    slot1: Literal[1, 2]
    match2_id: MatchId
    slot2: Literal[1, 2]
