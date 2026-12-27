"""
The statistics files MatchZy writes after every map: `MatchZy_Stats/<matchid>/
match_data_map<mapnumber>_<matchid>.csv` on the game server.

A file has a header row and a row per player: their identity (`matchid`, `mapnumber`, `steamid64`,
`team`, `name`) and 31 counters, as MatchZy 0.9.3 writes them (`DatabaseStats.cs`). The columns are
read by their names, so reordered or additional columns are fine. The file says nothing about the
map's score, its map or its winner: an organizer confirms those.

`mapnumber` counts from 0, while Bracket numbers games from 1. `matchid` is the run id of the config
the server loaded. Bots have SteamID 0, and are left out.
"""

import csv
import hashlib
import io
from dataclasses import dataclass

from bracket.models.enums import MATCHZY_STAT_COUNTERS
from bracket.utils.i18n import gettext
from bracket.utils.pydantic import clean_single_line_text
from bracket.utils.steam import is_player_account

MAX_FILE_BYTES = 256 * 1024
MAX_ROWS = 64
MAX_COUNTER = 2_147_483_647
IDENTITY_COLUMNS = ("matchid", "mapnumber", "steamid64", "team", "name")
REQUIRED_COLUMNS = (*IDENTITY_COLUMNS, *MATCHZY_STAT_COUNTERS)
# Where bots appear in a file.
BOT_STEAM_ID = 0


class StatsFileError(ValueError):
    """A file this can't read, with where: a row counts the header as row 1, like spreadsheets."""

    def __init__(self, message: str, *, row: int | None = None, column: str | None = None):
        super().__init__(message)
        self.message = message
        self.row = row
        self.column = column


@dataclass(frozen=True, slots=True)
class StatsRow:
    steam_id64: int
    team: str
    name: str
    counters: dict[str, int]


@dataclass(frozen=True, slots=True)
class StatsFile:
    run_id: int
    # MatchZy's map number, from 0.
    map_number: int
    rows: list[StatsRow]
    # SHA-256 of the file as received, which tells a repeated file from another one.
    digest: str

    @property
    def game_number(self) -> int:
        return self.map_number + 1


def _integer(value: str, *, row: int, column: str, minimum: int, maximum: int) -> int:
    text = value.strip()
    if not text.isascii() or not text.removeprefix("-").isdigit():
        raise StatsFileError(
            gettext("{column} in row {row} isn't a whole number", column=column, row=row),
            row=row,
            column=column,
        )
    try:
        number = int(text)
    except ValueError as exc:
        raise StatsFileError(
            gettext("{column} in row {row} isn't a whole number", column=column, row=row),
            row=row,
            column=column,
        ) from exc
    if not minimum <= number <= maximum:
        raise StatsFileError(
            gettext(
                "{column} in row {row} is out of range: {value}",
                column=column,
                row=row,
                value=number,
            ),
            row=row,
            column=column,
        )
    return number


def parse_stats_file(content: bytes) -> StatsFile:
    """Read a MatchZy statistics file. Raises `StatsFileError` with what is wrong, and where."""
    if len(content) > MAX_FILE_BYTES:
        raise StatsFileError(
            gettext(
                "The file is larger than the {size} KiB a statistics file can be.",
                size=MAX_FILE_BYTES // 1024,
            )
        )
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise StatsFileError(gettext("The file isn't UTF-8 text")) from error

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        records = list(reader)
    except csv.Error as error:
        raise StatsFileError(
            gettext("Row {row} isn't valid CSV", row=reader.line_num), row=reader.line_num
        ) from error
    records = [record for record in records if any(cell.strip() for cell in record)]
    if not records:
        raise StatsFileError(gettext("The file is empty"))

    header = [cell.strip() for cell in records[0]]
    duplicates = sorted({cell for cell in header if header.count(cell) > 1})
    if duplicates:
        raise StatsFileError(
            gettext("These columns are there twice: {columns}", columns=", ".join(duplicates)),
            row=1,
        )
    if missing := [column for column in REQUIRED_COLUMNS if column not in header]:
        raise StatsFileError(
            gettext(
                "This isn't a MatchZy statistics file: it lacks the columns {columns}",
                columns=", ".join(missing),
            ),
            row=1,
        )
    index = {column: header.index(column) for column in REQUIRED_COLUMNS}

    data = records[1:]
    if len(data) > MAX_ROWS:
        raise StatsFileError(
            gettext("A statistics file has at most {count} rows of players", count=MAX_ROWS)
        )

    run_ids: set[int] = set()
    map_numbers: set[int] = set()
    rows: list[StatsRow] = []
    seen: set[int] = set()
    for position, record in enumerate(data, start=2):
        if len(record) != len(header):
            raise StatsFileError(
                gettext(
                    "Row {row} has {count} values, while the header has {columns} columns",
                    row=position,
                    count=len(record),
                    columns=len(header),
                ),
                row=position,
            )
        run_ids.add(
            _integer(
                record[index["matchid"]],
                row=position,
                column="matchid",
                minimum=1,
                maximum=MAX_COUNTER,
            )
        )
        map_numbers.add(
            _integer(
                record[index["mapnumber"]],
                row=position,
                column="mapnumber",
                minimum=0,
                maximum=8,
            )
        )
        steam_id = _integer(
            record[index["steamid64"]],
            row=position,
            column="steamid64",
            minimum=0,
            maximum=2**63 - 1,
        )
        if steam_id == BOT_STEAM_ID:
            continue
        if not is_player_account(steam_id):
            raise StatsFileError(
                gettext(
                    "steamid64 in row {row} isn't the id of a player's Steam account", row=position
                ),
                row=position,
                column="steamid64",
            )
        if steam_id in seen:
            raise StatsFileError(
                gettext("The player of row {row} is in the file twice", row=position),
                row=position,
                column="steamid64",
            )
        seen.add(steam_id)
        rows.append(
            StatsRow(
                steam_id64=steam_id,
                team=clean_single_line_text(record[index["team"]])[:64],
                name=clean_single_line_text(record[index["name"]])[:64],
                counters={
                    counter: _integer(
                        record[index[counter]],
                        row=position,
                        column=counter,
                        minimum=0,
                        maximum=MAX_COUNTER,
                    )
                    for counter in MATCHZY_STAT_COUNTERS
                },
            )
        )

    if len(run_ids) > 1 or len(map_numbers) > 1:
        raise StatsFileError(gettext("The rows of a statistics file are of one map of one match"))
    if not rows:
        raise StatsFileError(gettext("The file has no players: only bots, or no rows at all"))
    return StatsFile(
        run_id=run_ids.pop(),
        map_number=map_numbers.pop(),
        rows=rows,
        digest=hashlib.sha256(content).hexdigest(),
    )
