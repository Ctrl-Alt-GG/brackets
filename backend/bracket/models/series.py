"""A match's series and the consequences of changing its result, as the API reports them."""

from enum import StrEnum

from bracket.models.db.match import MatchGame
from bracket.models.db.shared import ApiModel
from bracket.models.problems import Problem
from bracket.utils.id_types import MatchId, StageItemId, TeamId


class SeriesLengthSource(StrEnum):
    """Where a match's series length comes from."""

    # Kept since play started: a config was issued, a game confirmed or a result recorded.
    FROZEN = "frozen"
    # The match's own, which the organizers chose.
    MATCH = "match"
    # Its stage item's.
    STAGE_ITEM = "stage_item"


class MatchSeries(ApiModel):
    """A match's series: its length, its confirmed games and where it stands after them."""

    match_id: MatchId
    revision: int
    best_of: int
    best_of_source: SeriesLengthSource
    # Whether organizers can change the length: not while it is frozen by play.
    best_of_locked: bool
    games: list[MatchGame]
    # Games won so far, which is the result once the series is decided.
    wins1: int
    wins2: int
    decided: bool
    # The match's result as stored, which stays 0-0 until the series is decided.
    stage_item_input1_score: int
    stage_item_input2_score: int
    scoreless_result: bool


class ImpactedGame(ApiModel):
    """A confirmed game that stops counting."""

    game_number: int
    score1: int
    score2: int
    map_name: str | None
    has_stats: bool


class ImpactedMatch(ApiModel):
    """
    A later match whose competitors change. Its result, games, issued config and statistics belong
    to the teams that played or prepared it, so they are discarded with them.
    """

    match_id: MatchId
    revision: int
    # Who plays it, by team name in the order of its slots: before, and after the change. `None`
    # for a slot that is undecided.
    teams_before: list[str | None]
    teams_after: list[str | None]
    played: bool
    stage_item_input1_score: int
    stage_item_input2_score: int
    games: int
    run_id: int | None
    # The games it has statistics for, whether their scores are confirmed or not.
    statistics: int


class QualifierChange(ApiModel):
    """
    A team that already took a place of a later stage, which the change would give another team.
    The later stage keeps its teams: going back a stage and activating it again moves them.
    """

    stage_item_id: StageItemId
    position: int
    team_before_id: TeamId
    team_after_id: TeamId | None
    team_before: str
    team_after: str | None


class CorrectionImpact(ApiModel):
    """
    What a change to a match's result takes back besides the result itself. An organizer agrees to
    it by sending its `digest` with the edit again; it covers the revisions it was worked out from.
    """

    # This match's games that stop counting, because the series is decided sooner or awarded.
    voided_games: list[ImpactedGame]
    # This match's issued config that is retired, as an awarded result makes it pointless.
    retired_run_id: int | None
    # The statistics of games of this match without a confirmed score, which won't count.
    dropped_statistics: int
    matches: list[ImpactedMatch]
    qualifiers: list[QualifierChange]
    digest: str

    @property
    def has_consequences(self) -> bool:
        return bool(
            self.voided_games
            or self.retired_run_id is not None
            or self.dropped_statistics
            or self.matches
            or self.qualifiers
        )


class StaleRevisionProblem(Problem):
    """The match changed since the edit was made. Its current revision is `revision`."""

    revision: int


class ImpactProblem(Problem):
    """The edit takes back more than the result itself, which the organizer has to agree to."""

    revision: int
    impact: CorrectionImpact
