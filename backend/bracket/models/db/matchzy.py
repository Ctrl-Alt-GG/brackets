"""A tournament's MatchZy settings, and the configs issued to its servers, as the API has them."""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import ConfigDict, Field, StringConstraints, model_validator

from bracket.models.db.match import MatchGameBody
from bracket.models.db.player import SteamId64
from bracket.models.db.shared import ApiModel, RequestModel
from bracket.models.enums import RunRetirement, SideType, VetoFirst
from bracket.models.problems import Problem
from bracket.utils.i18n import gettext
from bracket.utils.id_types import MatchId, PlayerId, TeamId, TournamentId
from bracket.utils.types import UtcDatetime

# A map as the game server names it: an official map such as "de_nuke", or a workshop map's id.
MapId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_]{1,64}$")]
MAX_MAP_POOL = 20
# How a game server sends its credentials.
SERVER_KEY_HEADER = "X-Bracket-Key"


class MatchZySettingsBody(RequestModel):
    """How the tournament's matches are set up on MatchZy servers."""

    # The maps to play or veto from, in order. A pool as long as a series plays it in order.
    map_pool: list[MapId] = Field(max_length=MAX_MAP_POOL)
    players_per_team: int = Field(ge=1, le=5)
    # Two-on-two games on Wingman maps.
    wingman: bool = False
    veto_first: VetoFirst = VetoFirst.TEAM1
    side_type: SideType = SideType.STANDARD

    @model_validator(mode="after")
    def fits_matchzy(self) -> Self:
        if len(set(self.map_pool)) < len(self.map_pool):
            raise ValueError(gettext("A map can be in the pool once"))
        if self.wingman and self.players_per_team > 2:
            raise ValueError(gettext("Wingman is played with at most two players per team"))
        return self


class MatchZySettings(MatchZySettingsBody):
    model_config = ConfigDict(from_attributes=True, extra="ignore")

    tournament_id: TournamentId
    # Whether game servers can load configs and send statistics. Disabling MatchZy revokes every
    # credential, and enabling it again issues new ones.
    enabled: bool


class MatchZyServerKey(ApiModel):
    """What a game server, or a script on it, needs to send statistics files."""

    header: str = SERVER_KEY_HEADER
    key: str
    upload_url: str


class ReadinessCode(StrEnum):
    NOT_ENABLED = "not_enabled"
    NOT_SCORED_PER_GAME = "not_scored_per_game"
    DRAFT_ROUND = "draft_round"
    TEAMS_UNKNOWN = "teams_unknown"
    ALREADY_PLAYED = "already_played"
    EMPTY_MAP_POOL = "empty_map_pool"
    MAP_POOL_TOO_SMALL = "map_pool_too_small"
    TOO_FEW_PLAYERS = "too_few_players"
    DUPLICATE_PLAYER = "duplicate_player"
    TEAM_NAME_EMPTY = "team_name_empty"
    TEAM_NAMES_IDENTICAL = "team_names_identical"
    # Notices, which don't keep a config from being issued.
    MAPS_IN_ORDER = "maps_in_order"
    MISSING_STEAM_IDS = "missing_steam_ids"


class ReadinessIssue(ApiModel):
    code: ReadinessCode
    message: str


class MatchZyPlayer(ApiModel):
    """A player as a config lists them."""

    player_id: PlayerId | None
    name: str
    steam_id64: SteamId64


class MatchZyMissingPlayer(ApiModel):
    """A player in a team's lineup who does not have a SteamID yet."""

    player_id: PlayerId
    name: str


class MatchZyTeam(ApiModel):
    """A team of a match as MatchZy gets it: team 1 is the match's first slot."""

    slot: int
    team_id: TeamId
    name: str
    # The name as MatchZy shows and records it: letters, digits, spaces, "_" and "-".
    label: str
    players: list[MatchZyPlayer]
    # Players of the lineup who can't be listed: they have no SteamID.
    missing_steam_ids: list[str]
    missing_steam_id_players: list[MatchZyMissingPlayer] = Field(default_factory=list)
    # Members of the team who aren't in its lineup for this tournament, and aren't listed.
    reserves: list[str]


class RosterChange(ApiModel):
    """A player whom the issued config lists differently from the lineup as it is now."""

    name: str
    slot: int
    # Whether the config lists them while the lineup doesn't have them, or the other way.
    in_config: bool


class MatchZyRun(ApiModel):
    """A config issued for a match, under the id MatchZy uses as its match id."""

    run_id: int
    match_id: MatchId | None
    best_of: int
    created: UtcDatetime
    retired: UtcDatetime | None
    retirement: RunRetirement | None
    # Whether a server can still load it: not once a game was confirmed or a result recorded.
    loadable: bool
    roster_changes: list[RosterChange]


class SavedStatistics(ApiModel):
    """Where a statistics file was saved: as the statistics of this game of this match."""

    match_id: MatchId
    game_number: int


class StatsFileProblem(Problem):
    """A file that isn't a statistics file this reads. A row counts the header as row 1."""

    row: int | None
    column: str | None


class MatchZyConfirmBody(MatchGameBody):
    """
    A game's score with its statistics file. A game that has other statistics keeps them unless
    the file replaces them on purpose (`replace`).
    """

    # FastAPI injects sibling multipart `UploadFile` fields when validating `Form()` models.
    model_config = ConfigDict(extra="ignore")

    replace: bool = False


class MatchZyPreparation(ApiModel):
    """
    What issuing a config for the match would give a server, and what keeps it from being issued.
    Issuing sends `digest` back, so that a config is issued as it was reviewed.
    """

    match_id: MatchId
    best_of: int
    teams: list[MatchZyTeam]
    map_pool: list[str]
    problems: list[ReadinessIssue]
    notices: list[ReadinessIssue]
    digest: str | None
    current_run: MatchZyRun | None


class MatchZyRunBody(RequestModel):
    """Issue the config that was reviewed, or replace the current one with it."""

    expected_digest: str
    replace: bool = False


class MatchZyCommand(ApiModel):
    """The console command that makes a server load a config, with the credential it carries."""

    command: str
    url: str
    header: str = SERVER_KEY_HEADER
    token: str


class ScoreboardPlayer(ApiModel):
    """A player's statistics of one game."""

    # `None` for a player the config didn't list.
    player_id: PlayerId | None
    # `None` when the server wrote no name that can be shown: none, or a Steam id or link.
    name: str | None
    kills: int
    deaths: int
    assists: int
    damage: int
    # Damage per round of the game, which a substitute shares with whom they replaced. `None` for
    # a game without rounds.
    adr: float | None
    # The share of kills that were headshots, in percent. `None` without kills.
    headshot_percentage: float | None
    enemy2ks: int
    enemy3ks: int
    enemy4ks: int
    enemy5ks: int
    v1_wins: int
    v2_wins: int
    entry_wins: int
    utility_damage: int
    enemies_flashed: int


class ScoreboardSide(ApiModel):
    """The players of a game who played for a slot of the match: `None` for those of neither."""

    slot: int | None
    players: list[ScoreboardPlayer]


class ScoreboardGame(ApiModel):
    game_number: int
    map_name: str | None
    score1: int
    score2: int
    has_stats: bool
    sides: list[ScoreboardSide]


class MatchScoreboard(ApiModel):
    """The confirmed games of a published match, with the statistics of those that have any."""

    match_id: MatchId
    games: list[ScoreboardGame]


class LeaderboardPlayer(ApiModel):
    """A player's totals over the tournament's published games with statistics."""

    player_id: PlayerId
    name: str
    # The team they play for in the tournament, while they are in its lineup.
    team_id: TeamId | None
    team_name: str | None
    games: int
    rounds: int
    kills: int
    deaths: int
    assists: int
    damage: int
    # `None` where the denominator is 0.
    kd: float | None
    adr: float | None
    headshot_percentage: float | None
    enemy4ks: int
    enemy5ks: int
    # Won 1v1 and 1v2 situations.
    clutch_wins: int
    entry_wins: int


class PlayerLeaderboard(ApiModel):
    players: list[LeaderboardPlayer]
