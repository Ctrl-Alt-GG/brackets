from typing import Any

from bracket.models.db.match import Match, MatchResultChangeRecord
from bracket.models.db.matchzy import (
    MatchScoreboard,
    MatchZyCommand,
    MatchZyPreparation,
    MatchZyRun,
    MatchZyServerKey,
    MatchZySettings,
    PlayerLeaderboard,
    SavedStatistics,
    StatsFileProblem,
)
from bracket.models.db.organizer import Organizer
from bracket.models.db.participation import (
    TournamentPlayer,
    TournamentTeam,
    TournamentTeamWithPlayers,
)
from bracket.models.db.player import PlayerWithSteamId
from bracket.models.db.ranking import Ranking
from bracket.models.db.shared import ApiModel
from bracket.models.db.stage_item_inputs import (
    StageItemInputOptionFinal,
    StageItemInputOptionTentative,
    StageItemInputUpdate,
)
from bracket.models.db.stage_tree import StageWithStageItems
from bracket.models.db.team import TeamWithMembers
from bracket.models.db.tournament import Tournament, TournamentWithAccess
from bracket.models.db.tournament_details import (
    StageItemInputStanding,
    TournamentAccess,
    TournamentDetails,
    TournamentWorkspace,
)
from bracket.models.db.user import Token, UserPublic
from bracket.models.problems import Problem
from bracket.models.series import ImpactProblem, MatchSeries, StaleRevisionProblem
from bracket.utils.id_types import StageId, StageItemId


class SuccessResponse(ApiModel):
    success: bool = True


class ProblemResponse(ApiModel):
    """A refusal that clients act on: see `bracket.models.problems`."""

    detail: Problem


class ResultConflictResponse(ApiModel):
    """The match changed since the edit, or the edit has consequences to agree to first."""

    detail: ImpactProblem | StaleRevisionProblem


RESULT_CONFLICTS: dict[int | str, dict[str, Any]] = {409: {"model": ResultConflictResponse}}


class StatsProblemResponse(ApiModel):
    """A statistics file that can't be read, or that its game can't take."""

    detail: StatsFileProblem | Problem


class DataResponse[DataT](ApiModel):
    data: DataT


class OrganizersResponse(DataResponse[list[Organizer]]):
    pass


class TournamentResponse(DataResponse[Tournament]):
    pass


class TournamentsResponse(DataResponse[list[TournamentWithAccess]]):
    pass


class TournamentDetailsResponse(DataResponse[TournamentDetails]):
    pass


class TournamentWorkspaceResponse(DataResponse[TournamentWorkspace]):
    pass


class TournamentAccessResponse(DataResponse[TournamentAccess]):
    pass


class PlayersResponse(DataResponse[list[PlayerWithSteamId]]):
    pass


class SinglePlayerResponse(DataResponse[PlayerWithSteamId]):
    pass


class PaginatedTournamentPlayers(ApiModel):
    count: int
    players: list[TournamentPlayer]


class TournamentPlayersResponse(DataResponse[PaginatedTournamentPlayers]):
    pass


class StagesWithStageItemsResponse(DataResponse[list[StageWithStageItems]]):
    pass


class SingleMatchResponse(DataResponse[Match]):
    pass


class MatchSeriesResponse(DataResponse[MatchSeries]):
    pass


class MatchResultChangesResponse(DataResponse[list[MatchResultChangeRecord]]):
    pass


class MatchZySettingsResponse(DataResponse[MatchZySettings]):
    pass


class MatchZyServerKeyResponse(DataResponse[MatchZyServerKey]):
    pass


class MatchZyPreparationResponse(DataResponse[MatchZyPreparation]):
    pass


class MatchZyRunResponse(DataResponse[MatchZyRun]):
    pass


class MatchZyCommandResponse(DataResponse[MatchZyCommand]):
    pass


class SavedStatisticsResponse(DataResponse[SavedStatistics]):
    pass


class MatchScoreboardResponse(DataResponse[MatchScoreboard]):
    pass


class PlayerLeaderboardResponse(DataResponse[PlayerLeaderboard]):
    pass


class TeamsResponse(DataResponse[list[TeamWithMembers]]):
    pass


class SingleTeamResponse(DataResponse[TeamWithMembers]):
    pass


class PaginatedTournamentTeams(ApiModel):
    count: int
    teams: list[TournamentTeamWithPlayers]


class TournamentTeamsResponse(DataResponse[PaginatedTournamentTeams]):
    pass


class TournamentTeamResponse(DataResponse[TournamentTeam]):
    pass


class UserPublicResponse(DataResponse[UserPublic]):
    pass


class TokenResponse(DataResponse[Token]):
    pass


class AuthFeatureFlags(ApiModel):
    user_registration_enabled: bool


class AuthFeatureFlagsResponse(DataResponse[AuthFeatureFlags]):
    pass


class RankingsResponse(DataResponse[list[Ranking]]):
    pass


class StandingsResponse(DataResponse[dict[StageItemId, list[StageItemInputStanding]]]):
    pass


class StageItemInputOptionsResponse(
    DataResponse[dict[StageId, list[StageItemInputOptionTentative | StageItemInputOptionFinal]]]
):
    pass


class StageRankingResponse(DataResponse[dict[StageItemId, list[StageItemInputUpdate]]]):
    pass
