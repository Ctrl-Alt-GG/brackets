"""
Refusals that clients act on, beyond showing their message: a stable code, the message in the
language of the request, and what the client needs to resolve it. They are sent as the `detail` of
the error answer, like the API's other messages.
"""

from enum import StrEnum

from fastapi import HTTPException

from bracket.models.db.shared import ApiModel


class ProblemCode(StrEnum):
    # The match changed since the edit was made: review it, then edit again.
    STALE_REVISION = "stale_revision"
    # The edit has consequences the organizer hasn't agreed to: see `CorrectionImpact`.
    IMPACT_NOT_ACKNOWLEDGED = "impact_not_acknowledged"
    # The readiness the organizer prepared from no longer holds.
    STALE_PREPARATION = "stale_preparation"
    # The match already has a config, which is only replaced on request.
    CONFIG_ALREADY_ISSUED = "config_already_issued"
    # The file belongs to a config that was replaced or retired.
    RUN_RETIRED = "run_retired"
    # The game has statistics of another file, which only an organizer replaces, explicitly.
    STATS_CONFLICT = "stats_conflict"
    # The game's score is confirmed: only organizers add its statistics, with the score.
    GAME_CONFIRMED = "game_confirmed"
    # The file isn't a MatchZy statistics export this version reads.
    INVALID_STATS_FILE = "invalid_stats_file"
    FILE_TOO_LARGE = "file_too_large"


class Problem(ApiModel):
    code: ProblemCode
    message: str


def problem_exception(status_code: int, problem: Problem) -> HTTPException:
    return HTTPException(status_code=status_code, detail=problem.model_dump(mode="json"))
