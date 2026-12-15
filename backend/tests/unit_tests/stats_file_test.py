import hashlib

import pytest

from bracket.logic.matchzy.stats_file import (
    MAX_FILE_BYTES,
    REQUIRED_COLUMNS,
    StatsFileError,
    parse_stats_file,
)
from bracket.logic.matchzy.teams import matchzy_team_label
from tests.matchzy_files import NATIVE_STEAM_IDS, native_export, player_row, stats_file


def test_a_native_export_is_read() -> None:
    content = native_export(12084)

    parsed = parse_stats_file(content)

    assert (parsed.run_id, parsed.map_number, parsed.game_number) == (12084, 0, 1)
    assert [row.steam_id64 for row in parsed.rows] == [
        int(id_) for id_ in NATIVE_STEAM_IDS.values()
    ]
    # Quoted commas and names beyond ASCII stay as written.
    assert [row.name for row in parsed.rows] == ["A1", "A2, the second", "B1", "Bɑlint"]
    assert parsed.rows[0].counters["damage"] == 1874
    assert parsed.rows[0].counters["head_shot_kills"] == 8
    assert parsed.digest == hashlib.sha256(content).hexdigest()


def test_a_byte_order_mark_and_reordered_or_extra_columns_are_fine() -> None:
    columns = ("extra", *reversed(REQUIRED_COLUMNS))
    content = b"\xef\xbb\xbf" + stats_file(
        7, 2, [player_row(NATIVE_STEAM_IDS["A1"], "Alpha", "A1", kills=3)], columns=columns
    )

    parsed = parse_stats_file(content)

    assert (parsed.run_id, parsed.game_number) == (7, 3)
    assert parsed.rows[0].counters["kills"] == 3


def test_bots_are_left_out() -> None:
    parsed = parse_stats_file(
        stats_file(
            7,
            0,
            [
                player_row("0", "Alpha", "BOT Eli"),
                player_row(NATIVE_STEAM_IDS["A1"], "Alpha", "A1"),
            ],
        )
    )

    assert [row.name for row in parsed.rows] == ["A1"]


def wrong(content: bytes) -> StatsFileError:
    with pytest.raises(StatsFileError) as error:
        parse_stats_file(content)
    return error.value


def test_missing_and_repeated_columns() -> None:
    missing = wrong(
        stats_file(
            7, 0, [player_row(NATIVE_STEAM_IDS["A1"], "A", "A1")], columns=REQUIRED_COLUMNS[:-1]
        )
    )
    repeated = wrong(
        stats_file(
            7,
            0,
            [player_row(NATIVE_STEAM_IDS["A1"], "A", "A1")],
            columns=(*REQUIRED_COLUMNS, "kills"),
        )
    )

    assert "enemies_flashed" in missing.message and missing.row == 1
    assert repeated.message == "These columns are there twice: kills"


def test_values_are_checked_with_their_row_and_column() -> None:
    good = player_row(NATIVE_STEAM_IDS["A1"], "A", "A1")
    negative = wrong(
        stats_file(7, 0, [good, player_row(NATIVE_STEAM_IDS["A2"], "A", "A2", kills=-1)])
    )
    text = wrong(stats_file(7, 0, [good | {"deaths": "many"}]))
    double_minus = wrong(stats_file(7, 0, [good | {"kills": "--1"}]))
    only_minus = wrong(stats_file(7, 0, [good | {"kills": "-"}]))
    huge = wrong(stats_file(7, 0, [good | {"damage": "2147483648"}]))

    assert (negative.row, negative.column) == (3, "kills")
    assert (text.row, text.column) == (2, "deaths")
    assert (double_minus.row, double_minus.column) == (2, "kills")
    assert (only_minus.row, only_minus.column) == (2, "kills")
    assert (huge.row, huge.column) == (2, "damage")


def test_rows_of_another_shape_map_or_match_are_refused() -> None:
    a1 = player_row(NATIVE_STEAM_IDS["A1"], "A", "A1")
    a2 = player_row(NATIVE_STEAM_IDS["A2"], "A", "A2")
    ragged = native_export(7).replace(b"A1,18,", b"A1,18,1,", 1)

    assert wrong(ragged).row == 2
    assert "one map of one match" in wrong(stats_file(7, 0, [a1, a2 | {"mapnumber": "1"}])).message
    assert "one map of one match" in wrong(stats_file(7, 0, [a1, a2 | {"matchid": "8"}])).message
    assert wrong(stats_file(7, 0, [a1, a1])).row == 3
    assert wrong(stats_file(7, 0, [player_row("12345", "A", "?")])).column == "steamid64"
    assert wrong(stats_file(7, 9, [a1])).column == "mapnumber"


@pytest.mark.parametrize(
    "content",
    [
        b"",
        stats_file(7, 0, []),
        stats_file(7, 0, [player_row("0", "A", "BOT Eli")]),
        b"\xff\xfe not UTF-8",
        b'matchid,"unterminated\n',
    ],
)
def test_files_without_players_or_that_are_not_csv_are_refused(content: bytes) -> None:
    wrong(content)


def test_a_file_has_a_limit() -> None:
    assert "larger than the 256 KiB" in wrong(b"x" * (MAX_FILE_BYTES + 1)).message
    many = [player_row(str(76561198000000100 + number), "A", "P") for number in range(65)]
    assert "at most 64 rows" in wrong(stats_file(7, 0, many)).message


@pytest.mark.parametrize(
    ("name", "label"),
    [
        ("N.A.V.I.", "NAVI"),
        ("Ninjas in Pyjamas", "Ninjas in Pyjamas"),
        ("Fnatic_2-B", "Fnatic_2-B"),
        ("Árvíztűrő", "Árvíztűrő"),
        ("!!!", ""),
        ("𝔄lpha", "lpha"),
    ],
)
def test_team_names_as_matchzy_keeps_them(name: str, label: str) -> None:
    assert matchzy_team_label(name) == label
