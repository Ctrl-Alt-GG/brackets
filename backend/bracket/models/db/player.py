from typing import Annotated, Self

from pydantic import BeforeValidator, Field, PrivateAttr, field_validator, model_validator

from bracket.models.db.shared import BaseModelORM, RequestModel
from bracket.utils.i18n import gettext
from bracket.utils.id_types import PlayerId
from bracket.utils.pydantic import ParticipantName, check_participant_names
from bracket.utils.steam import parse_steam_id
from bracket.utils.types import UtcDatetime


def _as_text(value: object) -> object:
    return str(value) if isinstance(value, int) else value


# A SteamID64 in decimal. It is sent as text: JSON numbers lose its last digits in browsers.
SteamId64 = Annotated[str, BeforeValidator(_as_text), Field(pattern=r"^\d{17}$")]


class PlayerInsertable(BaseModelORM):
    name: str
    created: UtcDatetime


class Player(PlayerInsertable):
    """
    Someone who plays. Players are shared by every tournament: one takes part in a tournament as an
    active member of one of its teams. Everyone who follows a tournament sees its players this way.
    """

    id: PlayerId


class PlayerWithSteamId(Player):
    """
    A player as organizers manage them, with the Steam account game servers know them by. The
    SteamID itself goes only to the organizers of the tournaments the player plays in: other
    organizers learn that the player has one.
    """

    has_steam_id: bool
    # `None` without a SteamID, and for an organizer of none of the player's tournaments.
    steam_id64: SteamId64 | None


def normalize_steam_id(value: str | None) -> str | None:
    """A SteamID in any form organizers paste, as a SteamID64. Empty means none."""
    if value is None or not value.strip():
        return None
    return str(parse_steam_id(value))


class PlayerBody(RequestModel):
    name: ParticipantName
    # A SteamID64, a steamcommunity.com/profiles/ link, a Steam2 or a Steam3 id. When it is left
    # out, the player's stays as it is; `null` or an empty text removes it.
    steam_id64: str | None = None

    @field_validator("steam_id64")
    @classmethod
    def read_steam_id(cls, value: str | None) -> str | None:
        return normalize_steam_id(value)

    @property
    def changes_steam_id(self) -> bool:
        return "steam_id64" in self.model_fields_set


class PlayerEntry(BaseModelORM):
    name: str
    steam_id64: str | None = None


def _split_name_and_steam_id(line: str) -> tuple[str, str]:
    """
    Split a player line into `(name, steam_id)` in linear time, separated by the last tab or,
    when there is no tab, by the last comma.
    """
    if "\t" in line:
        name, _, steam_id = line.rpartition("\t")
        return name.strip(), steam_id.strip()
    if "," in line:
        name, _, steam_id = line.rpartition(",")
        return name.strip(), steam_id.strip()
    return line, ""


def parse_player_lines(names: str, *, with_steam_ids: bool) -> list[PlayerEntry]:
    """
    One player per line: their name, and after it their SteamID when the list has them. Raises
    `ValueError` with the line of the first SteamID that can't be read.
    """
    entries: list[PlayerEntry] = []
    for number, line in enumerate(names.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        if not with_steam_ids:
            entries.append(PlayerEntry(name=stripped))
            continue
        name, steam_id = _split_name_and_steam_id(stripped)
        try:
            entries.append(PlayerEntry(name=name, steam_id64=normalize_steam_id(steam_id)))
        except ValueError as error:
            raise ValueError(
                gettext("Line {line}: {problem}", line=number, problem=str(error))
            ) from error
    return entries


MAX_BULK_PLAYERS = 256


class PlayerMultiBody(RequestModel):
    names: str = Field(..., min_length=1)
    # Every line has the player's SteamID after their name, separated by a tab or a comma.
    with_steam_ids: bool = False
    _parsed_players: list[PlayerEntry] = PrivateAttr(default_factory=list)

    @model_validator(mode="after")
    def validate_names(self) -> Self:
        entries = parse_player_lines(self.names, with_steam_ids=self.with_steam_ids)
        if not entries:
            raise ValueError(gettext("Enter at least one player"))
        if len(entries) > MAX_BULK_PLAYERS:
            raise ValueError(
                gettext(
                    "Import at most {maximum} players at once",
                    maximum=MAX_BULK_PLAYERS,
                )
            )
        check_participant_names([entry.name for entry in entries])
        steam_ids = [entry.steam_id64 for entry in entries if entry.steam_id64 is not None]
        if len(set(steam_ids)) < len(steam_ids):
            raise ValueError(gettext("A SteamID is in the list more than once"))
        self._parsed_players = entries
        return self

    @property
    def players(self) -> list[PlayerEntry]:
        return self._parsed_players
