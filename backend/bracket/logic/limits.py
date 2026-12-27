"""Operational caps that keep a single tournament or team within safe resource bounds."""

from enum import StrEnum

from fastapi import HTTPException
from starlette import status

from bracket.utils.i18n import gettext, gettext_noop


class Limit(StrEnum):
    """
    What can be created in bounded numbers, keyed by the message shown when the cap is exceeded.
    """

    TEAMS = gettext_noop(
        "That would be more than the {maximum} teams in a tournament that are allowed."
    )
    # Active and inactive members together.
    PLAYERS = gettext_noop(
        "That would be more than the {maximum} players in a team that are allowed."
    )
    # The tournaments an account owns. Those it only helps run don't count.
    TOURNAMENTS = gettext_noop(
        "That would be more than the {maximum} tournaments an account can own."
    )
    STAGES = gettext_noop(
        "That would be more than the {maximum} stages in a tournament that are allowed."
    )
    STAGE_ITEMS = gettext_noop(
        "That would be more than the {maximum} stage items in a tournament that are allowed."
    )
    # Every round of the tournament counts: those a format creates with its stage item as well as
    # the Swiss rounds an organizer adds one at a time.
    ROUNDS = gettext_noop(
        "That would be more than the {maximum} rounds in a tournament that are allowed."
    )
    RANKINGS = gettext_noop(
        "That would be more than the {maximum} rankings in a tournament that are allowed."
    )
    DIRECTORY_TEAMS = gettext_noop(
        "That would be more than the {maximum} shared teams that are allowed."
    )
    DIRECTORY_PLAYERS = gettext_noop(
        "That would be more than the {maximum} shared players that are allowed."
    )


LIMITS: dict[Limit, int] = {
    Limit.TEAMS: 128,
    Limit.PLAYERS: 64,
    Limit.TOURNAMENTS: 128,
    Limit.STAGES: 16,
    Limit.STAGE_ITEMS: 64,
    Limit.ROUNDS: 64,
    Limit.RANKINGS: 16,
    Limit.DIRECTORY_TEAMS: 2048,
    Limit.DIRECTORY_PLAYERS: 8192,
}


def check_limit(limit: Limit, existing_count: int, additions: int = 1) -> None:
    """Refuse to create `additions` more when `existing_count` would exceed the cap."""
    maximum = LIMITS[limit]
    if additions > 0 and existing_count + additions > maximum:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, gettext(limit.value, maximum=maximum))
