"""MatchZy statistics files for tests: the native export fixture, and files built row by row."""

import csv
import io
from pathlib import Path

from bracket.logic.matchzy.stats_file import REQUIRED_COLUMNS
from bracket.models.enums import MATCHZY_STAT_COUNTERS

# A two-on-two map in MatchZy 0.9.3's export format (`DatabaseStats.cs`), for config 12084 and its
# first map. It was written from that code, not exported by a game server.
NATIVE_EXPORT = Path(__file__).parent / "assets" / "matchzy" / "match_data_map0_12084.csv"
NATIVE_STEAM_IDS = {
    "A1": "76561198000000001",
    "A2": "76561198000000002",
    "B1": "76561198000000011",
    "B2": "76561198000000012",
}


def native_export(run_id: int, map_number: int = 0) -> bytes:
    """The fixture, as the server of config `run_id` writes it after map `map_number`."""
    lines = NATIVE_EXPORT.read_text(encoding="utf-8").splitlines(keepends=True)
    return (
        lines[0]
        + "".join(line.replace("12084,0,", f"{run_id},{map_number},", 1) for line in lines[1:])
    ).encode()


def player_row(steam_id64: str, team: str, name: str, **counters: int) -> dict[str, str]:
    return {
        "steamid64": steam_id64,
        "team": team,
        "name": name,
        **{counter: str(counters.get(counter, 0)) for counter in MATCHZY_STAT_COUNTERS},
    }


def stats_file(
    run_id: int,
    map_number: int,
    rows: list[dict[str, str]],
    *,
    columns: tuple[str, ...] = REQUIRED_COLUMNS,
) -> bytes:
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        values = {"matchid": str(run_id), "mapnumber": str(map_number), **row}
        writer.writerow([values.get(column, "0") for column in columns])
    return output.getvalue().encode()
