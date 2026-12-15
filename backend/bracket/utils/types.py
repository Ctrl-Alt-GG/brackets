from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, NewType

from pydantic import AfterValidator, AwareDatetime

JsonDict = dict[str, Any]
JsonList = list[Any]
JsonObject = JsonDict | JsonList

ELO = NewType("ELO", int)


def utc_now() -> datetime:
    """Current UTC timestamp."""
    return datetime.now(UTC)


def ensure_utc(value: datetime) -> datetime:
    """Normalize a timezone-aware datetime to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


UtcDatetime = Annotated[AwareDatetime, AfterValidator(ensure_utc)]


def assert_some[T](result: T | None) -> T:
    assert result is not None
    return result
