import re
from typing import Annotated

from pydantic import AfterValidator, StringConstraints

from bracket.utils.i18n import gettext

# What a team or player name may be. They are shown in brackets and schedules, so they are short.
PARTICIPANT_NAME_MAX_LENGTH = 30

# C0/C1 control characters, Unicode line/paragraph separators, and BiDi override/isolate controls.
_FORBIDDEN_TEXT_CHARS = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069]"
)


def clean_single_line_text(value: str) -> str:
    """Strip control, line-break, and BiDi characters from external single-line strings."""
    return _FORBIDDEN_TEXT_CHARS.sub("", value).strip()


def validate_single_line_text(value: str) -> str:
    """Refuse embedded newlines, control characters, and BiDi overrides in user-typed fields."""
    if _FORBIDDEN_TEXT_CHARS.search(value):
        raise ValueError(gettext("Text must not contain line breaks or control characters"))
    return value


# A name typed into a form. Surrounding whitespace is dropped and the name can't be blank.
Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    AfterValidator(validate_single_line_text),
]
ParticipantName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=PARTICIPANT_NAME_MAX_LENGTH),
    AfterValidator(validate_single_line_text),
]


DASHBOARD_ENDPOINT_MAX_LENGTH = 64


def validate_dashboard_endpoint(value: str | None) -> str | None:
    """
    A tournament's custom Details link, or `None` without one.

    It is a segment of the page's URL, so only URL-safe characters are allowed. It also needs a
    letter: the frontend reads a link of only digits as a tournament id. It is stored in lowercase
    and looked up in any case, so a link typed with other capitals still works, and two links
    can't differ only by case.
    """
    if value is None or not value.strip():
        return None

    value = value.strip().lower()
    if len(value) > DASHBOARD_ENDPOINT_MAX_LENGTH:
        raise ValueError(
            gettext(
                "The Details link can be at most {maximum} characters long",
                maximum=DASHBOARD_ENDPOINT_MAX_LENGTH,
            )
        )
    if not re.fullmatch(r"[a-z0-9_-]*[a-z][a-z0-9_-]*", value):
        raise ValueError(
            gettext(
                'Use only letters, numbers, "-" and "_" in the Details link, with at least one '
                "letter"
            )
        )

    return value


DashboardEndpoint = Annotated[str | None, AfterValidator(validate_dashboard_endpoint)]


def check_participant_names(names: list[str]) -> None:
    for name in names:
        if not name:
            raise ValueError(gettext("Every entry needs a name"))
        validate_single_line_text(name)
        if len(name) > PARTICIPANT_NAME_MAX_LENGTH:
            raise ValueError(
                gettext(
                    '"{name}" is longer than the {maximum} characters a name can have',
                    maximum=PARTICIPANT_NAME_MAX_LENGTH,
                    name=name,
                )
            )
