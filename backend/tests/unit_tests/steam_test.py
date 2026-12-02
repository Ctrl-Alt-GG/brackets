import pytest

from bracket.utils.steam import MAX_STEAM_ID64, MIN_STEAM_ID64, parse_steam_id

GABEN = 76561197960287930


@pytest.mark.parametrize(
    "text",
    [
        "76561197960287930",
        " 76561197960287930 ",
        "https://steamcommunity.com/profiles/76561197960287930",
        "https://steamcommunity.com/profiles/76561197960287930/",
        "steamcommunity.com/profiles/76561197960287930",
        "http://www.steamcommunity.com/profiles/76561197960287930",
        "STEAM_0:0:11101",
        "STEAM_1:0:11101",
        "steam_0:0:11101",
        "[U:1:22202]",
    ],
)
def test_the_forms_organizers_paste_name_one_account(text: str) -> None:
    assert parse_steam_id(text) == GABEN


def test_the_account_number_takes_the_middle_part_of_a_steam2_id() -> None:
    assert parse_steam_id("STEAM_0:1:11101") == GABEN + 1


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            "https://steamcommunity.com/id/gabelogannewell",
            "A profile link with a custom name doesn't show the account",
        ),
        ("gabelogannewell", "Enter a SteamID64"),
        ("7656119796028793", "Enter a SteamID64"),
        ("STEAM_0:2:11101", "Enter a SteamID64"),
        ("[U:2:22202]", "Enter a SteamID64"),
        ("[G:1:22202]", "Enter a SteamID64"),
        ("https://steamcommunity.com/profiles/76561197960287930/games", "Enter a SteamID64"),
        ("76561197960265728", "This isn't the id of a player's Steam account"),
        ("76561202255233024", "This isn't the id of a player's Steam account"),
        ("[U:1:0]", "This isn't the id of a player's Steam account"),
        ("STEAM_0:0:2147483648", "This isn't the id of a player's Steam account"),
    ],
)
def test_what_names_no_player_account_is_refused(text: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_steam_id(text)


def test_the_range_of_player_accounts() -> None:
    assert parse_steam_id(str(MIN_STEAM_ID64)) == MIN_STEAM_ID64
    assert parse_steam_id(str(MAX_STEAM_ID64)) == MAX_STEAM_ID64
    assert MAX_STEAM_ID64 == 76561202255233023
