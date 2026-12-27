from pydantic import Field

from bracket.models.db.match import MAX_MINUTES
from bracket.models.db.shared import BaseModelORM, RequestModel
from bracket.models.enums import TournamentStatus
from bracket.utils.id_types import TournamentId
from bracket.utils.pydantic import DashboardEndpoint, Name
from bracket.utils.types import UtcDatetime


class TournamentInsertable(BaseModelORM):
    name: str
    created: UtcDatetime
    start_time: UtcDatetime
    duration_minutes: int = Field(..., ge=1)
    margin_minutes: int = Field(..., ge=0)
    dashboard_public: bool
    dashboard_endpoint: str | None = None
    logo_path: str | None = None
    status: TournamentStatus = TournamentStatus.OPEN


class Tournament(TournamentInsertable):
    id: TournamentId
    # How far the published matches have got. A tournament whose matches all have a result is
    # over, also while its organizer hasn't archived it yet.
    matches_total: int = 0
    matches_played: int = 0
    last_match_end: UtcDatetime | None = None
    # A Swiss stage is active or still to come. Its rounds are drawn one at a time, so more
    # matches can follow even when every published one has a result.
    more_rounds_possible: bool = False


class TournamentWithAccess(Tournament):
    # Whether whoever asked can manage the tournament, or only follow it.
    can_manage: bool


class TournamentBody(RequestModel):
    """A tournament's settings, when it is created and when they change."""

    start_time: UtcDatetime
    name: Name
    dashboard_public: bool
    dashboard_endpoint: DashboardEndpoint = None
    duration_minutes: int = Field(..., ge=1, le=MAX_MINUTES)
    margin_minutes: int = Field(..., ge=0, le=MAX_MINUTES)


class TournamentChangeStatusBody(RequestModel):
    status: TournamentStatus
