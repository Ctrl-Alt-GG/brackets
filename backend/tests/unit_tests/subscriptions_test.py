import pytest
from fastapi import HTTPException

from bracket.logic.limits import LIMITS, Limit, check_limit

MAXIMUM = LIMITS[Limit.TEAMS]


@pytest.mark.parametrize(
    ("existing", "additions"),
    [
        (0, 1),
        (MAXIMUM - 1, 1),
        (MAXIMUM - 3, 3),
        # Creating nothing more is never refused, also above a limit that was lowered since.
        (MAXIMUM + 5, 0),
    ],
)
def test_creating_up_to_the_limit(existing: int, additions: int) -> None:
    check_limit(Limit.TEAMS, existing, additions)


@pytest.mark.parametrize(("existing", "additions"), [(MAXIMUM, 1), (MAXIMUM - 2, 3)])
def test_creating_past_the_limit(existing: int, additions: int) -> None:
    with pytest.raises(HTTPException) as refused:
        check_limit(Limit.TEAMS, existing, additions)
    assert refused.value.status_code == 400
    assert refused.value.detail == (
        f"That would be more than the {MAXIMUM} teams in a tournament that are allowed."
    )
