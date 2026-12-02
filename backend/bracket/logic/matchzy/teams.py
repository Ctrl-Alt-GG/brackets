"""Teams as MatchZy names them."""


def matchzy_team_label(name: str) -> str:
    """
    A team's name as MatchZy keeps it: it removes everything but letters, the digits 0-9, spaces,
    "_" and "-" (`[^\\p{L}0-9 _-]`). It works on UTF-16 units, so letters outside the Basic
    Multilingual Plane go too. "N.A.V.I." becomes "NAVI".
    """
    return "".join(
        character
        for character in name
        if (character.isalpha() and ord(character) <= 0xFFFF) or character in "0123456789 _-"
    )
