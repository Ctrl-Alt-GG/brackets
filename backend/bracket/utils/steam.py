"""
Steam account ids, as organizers copy them from Steam or a game server, read as SteamID64.

Only individual accounts of Steam's public universe identify players: a SteamID64 is their account
number above `STEAM_ID64_BASE`. Organizers paste one of the forms Steam and game servers show:

- the SteamID64 itself, `76561197960287930`;
- a profile link that contains it, `https://steamcommunity.com/profiles/76561197960287930`;
- the Steam2 id, `STEAM_0:0:11101` (or `STEAM_1:…`), whose account number is twice the last
  part plus the middle one;
- the Steam3 id, `[U:1:22202]`, with the account number at the end.

Profile links with a custom name (`/id/…`) name no account, and are refused: only Steam can resolve
them.
"""

import re

from bracket.utils.i18n import gettext

STEAM_ID64_BASE = 76_561_197_960_265_728
MIN_STEAM_ID64 = STEAM_ID64_BASE + 1
MAX_STEAM_ID64 = STEAM_ID64_BASE + 2**32 - 1

_STEAM_ID64 = re.compile(r"\d{17}")
_PROFILE_LINK = re.compile(r"(?:https?://)?(?:www\.)?steamcommunity\.com/profiles/(\d{17})/?", re.I)
_VANITY_LINK = re.compile(r"(?:https?://)?(?:www\.)?steamcommunity\.com/id/[^/]+/?", re.I)
_STEAM2 = re.compile(r"STEAM_[01]:([01]):(\d{1,10})", re.I)
_STEAM3 = re.compile(r"\[U:1:(\d{1,10})\]", re.I)


def parse_steam_id(text: str) -> int:
    """The SteamID64 of the account `text` names. Raises `ValueError` with a message to show."""
    value = text.strip()
    steam_id64: int | None = None
    if _STEAM_ID64.fullmatch(value):
        steam_id64 = int(value)
    elif profile := _PROFILE_LINK.fullmatch(value):
        steam_id64 = int(profile[1])
    elif steam2 := _STEAM2.fullmatch(value):
        steam_id64 = STEAM_ID64_BASE + int(steam2[2]) * 2 + int(steam2[1])
    elif steam3 := _STEAM3.fullmatch(value):
        steam_id64 = STEAM_ID64_BASE + int(steam3[1])
    elif _VANITY_LINK.fullmatch(value):
        raise ValueError(
            gettext(
                "A profile link with a custom name doesn't show the account. Copy the SteamID64 "
                "from the profile instead."
            )
        )

    if steam_id64 is None:
        raise ValueError(
            gettext(
                "Enter a SteamID64, a steamcommunity.com/profiles/ link, a STEAM_0:… id or a "
                "[U:1:…] id"
            )
        )
    if not MIN_STEAM_ID64 <= steam_id64 <= MAX_STEAM_ID64:
        raise ValueError(gettext("This isn't the id of a player's Steam account"))
    return steam_id64


def is_player_account(steam_id64: int) -> bool:
    return MIN_STEAM_ID64 <= steam_id64 <= MAX_STEAM_ID64
