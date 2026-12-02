"""
The closed sets of values that the ORM mappings, the API models and the application share.

This module imports none of them, so each can depend on it.
"""

from enum import StrEnum, auto

from bracket.utils.i18n import gettext, gettext_noop
from bracket.utils.types import EnumAutoStr


class UserAccountType(EnumAutoStr):
    REGULAR = auto()


class TournamentRole(EnumAutoStr):
    """How someone runs a tournament: its owner, or an organizer the owner added."""

    OWNER = auto()
    COLLABORATOR = auto()


class TournamentStatus(EnumAutoStr):
    OPEN = auto()
    ARCHIVED = auto()


class StageType(EnumAutoStr):
    ROUND_ROBIN = auto()
    SINGLE_ELIMINATION = auto()
    SWISS = auto()

    @property
    def display_label(self) -> str:
        """The format's name in a sentence, such as "Round robin"."""
        return STAGE_TYPE_LABELS[self]

    @property
    def default_name(self) -> str:
        """The name a stage item of this format is stored with when it is created without one."""
        return self.display_label.title()

    @property
    def translated_label(self) -> str:
        """`display_label` in the language of the request."""
        return gettext(self.display_label)

    @property
    def supports_dynamic_number_of_rounds(self) -> bool:
        """Swiss rounds are drawn one at a time; the other formats get all of theirs up front."""
        return self is StageType.SWISS


STAGE_TYPE_LABELS = {
    StageType.ROUND_ROBIN: gettext_noop("Round robin"),
    StageType.SINGLE_ELIMINATION: gettext_noop("Single elimination"),
    StageType.SWISS: gettext_noop("Swiss"),
}


class ScoringMode(EnumAutoStr):
    """
    What organizers enter for a stage item's matches. With `DIRECT`, a match's score, in whatever
    unit the event counts. With `PER_GAME`, the final score of each game of a series, from which
    the series result follows in games won.
    """

    DIRECT = auto()
    PER_GAME = auto()


class ResultChange(EnumAutoStr):
    """What a change to a match's official result did, as its correction history records it."""

    # A game was confirmed, or its score corrected.
    GAME_SAVED = auto()
    GAME_RETRACTED = auto()
    # A game stopped counting: the series was decided before it, awarded, or reset.
    GAME_VOIDED = auto()
    RESULT_RECORDED = auto()
    WALKOVER_AWARDED = auto()
    RESULT_RETRACTED = auto()
    # A result was discarded because its match got other competitors.
    RESULT_VOIDED = auto()


class VetoFirst(StrEnum):
    """Which team bans first in MatchZy's map veto. The values are MatchZy's own."""

    TEAM1 = "team1"
    TEAM2 = "team2"
    RANDOM = "random"


class SideType(StrEnum):
    """How MatchZy picks the starting sides of a map. The values are MatchZy's own."""

    STANDARD = "standard"
    ALWAYS_KNIFE = "always_knife"
    NEVER_KNIFE = "never_knife"
    RANDOM = "random"


class RunRetirement(EnumAutoStr):
    """Why an issued MatchZy config stopped being the match's current one."""

    REPLACED = auto()
    # The match got other competitors, its result was awarded, or its stage was left.
    INVALIDATED = auto()


# The counters of a player's statistics in a MatchZy export, by the names of its columns.
MATCHZY_STAT_COUNTERS = (
    "kills",
    "deaths",
    "damage",
    "assists",
    "enemy5ks",
    "enemy4ks",
    "enemy3ks",
    "enemy2ks",
    "utility_count",
    "utility_damage",
    "utility_successes",
    "utility_enemies",
    "flash_count",
    "flash_successes",
    "health_points_removed_total",
    "health_points_dealt_total",
    "shots_fired_total",
    "shots_on_target_total",
    "v1_count",
    "v1_wins",
    "v2_count",
    "v2_wins",
    "entry_count",
    "entry_wins",
    "equipment_value",
    "money_saved",
    "kill_reward",
    "live_time",
    "head_shot_kills",
    "cash_earned",
    "enemies_flashed",
)
