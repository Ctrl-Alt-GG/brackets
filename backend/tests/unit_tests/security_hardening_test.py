import logging
import pickle
import time
from unittest.mock import AsyncMock, patch

import pytest
from bcrypt import gensalt, hashpw
from cashews import Cache
from fastapi import HTTPException, Request
from pydantic import SecretStr, TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from bracket.config import Config
from bracket.logic.matchzy import configs
from bracket.logic.matchzy.stats_file import parse_stats_file
from bracket.models.db.match import CorrectionReason, MapName, MatchBody
from bracket.models.db.matchzy import MatchZyConfirmBody
from bracket.models.db.organizer import OrganizerCreateBody
from bracket.models.db.player import PlayerMultiBody, parse_player_lines
from bracket.models.db.team import TeamMultiBody
from bracket.models.db.user import UserPublic
from bracket.routes import matchzy, organizers
from bracket.utils.cache import cache
from bracket.utils.id_types import TournamentId, UserId
from bracket.utils.logging import SanitizedLogFormatter
from bracket.utils.pydantic import Name, ParticipantName
from bracket.utils.security import verify_password
from bracket.utils.types import utc_now
from tests.matchzy_files import NATIVE_STEAM_IDS, player_row, stats_file


@pytest.mark.asyncio
async def test_cache_disables_pickle_deserialization() -> None:
    for backend in cache._backends.values():
        assert backend.serializer is not None
        assert type(backend.serializer._pickler).__name__ == "NonPickler"

    redis_cache = Cache()
    backend = redis_cache.setup(
        "redis://localhost:6379/0",
        suppress=True,
        pickle_type="null",
        check_repr=False,
    )
    serializer = backend.serializer
    assert serializer is not None
    assert type(serializer._pickler).__name__ == "NonPickler"

    # Unprefixed pickle bytes are safely ignored as a cache miss without calling `pickle.loads`.
    raw_pickle = pickle.dumps({"key": "value"})
    decoded = await serializer.decode(backend, "bracket:cache:test", raw_pickle, None)
    assert decoded is None

    encoded = await serializer.encode(backend, "bracket:cache:test", b'{"ok":true}', 5)
    assert encoded == b'bytes:{"ok":true}'
    assert await serializer.decode(backend, "bracket:cache:test", encoded, None) == (b'{"ok":true}')


def test_player_lines_parser_is_linear_on_large_whitespace_and_refuses_blank_names() -> None:
    # Regression test for quadratic backtracking on long whitespace lines without separators.
    pathological = "A" + " " * 200_000 + "B"
    started = time.perf_counter()
    entries = parse_player_lines(pathological, with_steam_ids=True)
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert elapsed_ms < 200
    assert len(entries) == 1 and entries[0].steam_id64 is None

    started = time.perf_counter()
    with pytest.raises(ValidationError, match="longer than the 30 characters"):
        PlayerMultiBody(names=pathological, with_steam_ids=True)
    assert (time.perf_counter() - started) * 1000 < 200

    with pytest.raises(ValidationError, match="Every entry needs a name"):
        PlayerMultiBody(names=", 76561197960287930", with_steam_ids=True)

    with pytest.raises(ValidationError, match="Import at most 256 players at once"):
        PlayerMultiBody(names="\n".join(f"Player {i}" for i in range(257)))

    with pytest.raises(ValidationError, match="Import at most 128 teams at once"):
        TeamMultiBody(names="\n".join(f"Team {i}" for i in range(129)))


@pytest.mark.parametrize(
    "bad_text",
    [
        "Line1\nLine2",
        "Line1\rLine2",
        "Null\x00Byte",
        "Escape\x1b[31mRed",
        "Spoof\u202egnp.exe",
        "Isolate\u2066abc",
    ],
)
def test_single_line_text_rejects_newlines_control_chars_and_bidi_overrides(
    bad_text: str,
) -> None:
    for annotated_type in (Name, ParticipantName, MapName, CorrectionReason):
        adapter = TypeAdapter(annotated_type)
        with pytest.raises(ValidationError, match="line breaks or control characters"):
            adapter.validate_python(bad_text)


def test_stats_file_strips_control_and_bidi_characters_from_server_names() -> None:
    parsed = parse_stats_file(
        stats_file(
            7,
            0,
            [
                player_row(
                    NATIVE_STEAM_IDS["A1"],
                    "Alpha\u202e\x1bTeam",
                    "Player\x07\u2066One",
                    kills=5,
                )
            ],
        )
    )
    assert parsed.rows[0].team == "AlphaTeam"
    assert parsed.rows[0].name == "PlayerOne"


@pytest.mark.parametrize(
    ("overrides", "error_match"),
    [
        ({"base_url": 'https://example.org" ; quit'}, "BASE_URL"),
        ({"base_url": "ftp://example.org"}, "BASE_URL"),
        ({"base_url": "https://user:pass@example.org"}, "BASE_URL"),
        ({"base_url": "https://example.org?x=1"}, "BASE_URL"),
        ({"matchzy_base_url": 'https://cs2.example.org/"bad"'}, "MATCHZY_BASE_URL"),
        ({"api_prefix": '/api"bad'}, "API_PREFIX"),
        ({"api_prefix": "api"}, "API_PREFIX"),
        ({"cors_origin_regex": "[unterminated"}, "CORS_ORIGIN_REGEX"),
    ],
)
def test_config_rejects_unsafe_urls_api_prefix_and_invalid_cors_regex(
    overrides: dict[str, str], error_match: str
) -> None:
    defaults = {
        "jwt_secret": SecretStr("a" * 32),
        "pg_dsn": "postgresql://user:pass@localhost:5432/db",
    }
    with pytest.raises(ValidationError, match=error_match):
        Config(**(defaults | overrides))  # type: ignore[arg-type]


def test_oversized_and_multibyte_passwords_do_not_crash_legacy_bcrypt_verification() -> None:
    legacy_bcrypt_hash = hashpw(b"shortpassword123", gensalt(rounds=4)).decode()

    assert verify_password("A" * 5000, legacy_bcrypt_hash) == (False, None)
    # 50 two-byte UTF-8 characters (<= 72 chars, 100 UTF-8 bytes > bcrypt's 72-byte limit).
    assert verify_password("\u00e1" * 50, legacy_bcrypt_hash) == (False, None)
    valid, upgraded = verify_password("shortpassword123", legacy_bcrypt_hash)
    assert valid is True
    assert upgraded is not None and upgraded.startswith("$argon2id$")


def test_request_models_forbid_extra_fields_while_multipart_confirm_ignores_upload_file() -> None:
    with pytest.raises(ValidationError) as rejected:
        MatchBody.model_validate({"expected_revision": 0, "unexpected_field": True})
    assert rejected.value.errors()[0]["type"] == "extra_forbidden"

    confirmed = MatchZyConfirmBody.model_validate(
        {"score1": 13, "score2": 7, "expected_revision": 0, "file": "ignored-multipart-part"}
    )
    assert (confirmed.score1, confirmed.score2) == (13, 7)


def test_sanitized_log_formatter_strips_newlines_and_control_chars() -> None:
    formatter = SanitizedLogFormatter(fmt="[%(levelname)s] %(message)s")
    record = logging.LogRecord(
        name="bracket",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="Unhandled error for GET %s",
        args=("/api/ping\n[INFO] forged-entry\r\x1b[31m",),
        exc_info=None,
    )
    formatted = formatter.format(record)
    assert "\n" not in formatted
    assert "\r" not in formatted
    assert "\x1b" not in formatted
    assert "forged-entry" in formatted


@pytest.mark.parametrize("separator", ["\r\n", "\r", "\n", "\x1b", "\x85", "\u2028", "\u2029"])
async def test_matchzy_refusal_is_single_line_before_formatting(
    caplog: pytest.LogCaptureFixture, separator: str
) -> None:
    request = Request({"type": "http", "client": (f"192.0.2.1{separator}extra", 1234)})
    with (
        patch.object(configs, "load_config_for_server", side_effect=HTTPException(403)),
        pytest.raises(HTTPException) as refused,
    ):
        await matchzy.load_matchzy_config(
            request, AsyncMock(spec=AsyncSession), TournamentId(42), 7, "private-key"
        )

    assert refused.value.status_code == 403
    assert caplog.messages == [
        "Security event: refused MatchZy config load for tournament 42 run 7 from 192.0.2.1 extra"
    ]


async def test_organizer_log_sanitizes_only_the_logged_email(
    caplog: pytest.LogCaptureFixture,
) -> None:
    owner = UserPublic(id=UserId(5), email="owner@example.org", name="Owner", created=utc_now())
    session = AsyncMock(spec=AsyncSession)
    # Exercise the logging boundary independently of EmailStr validation.
    email = "helper\r\nextra\u2028line@example.org"
    body = OrganizerCreateBody.model_construct(email=email)
    with patch.object(organizers, "add_organizer", return_value=[]) as add:
        await organizers.add_tournament_organizer(session, TournamentId(42), body, owner)

    add.assert_awaited_once_with(session, 42, email)
    assert caplog.messages == [
        "Security event: owner 5 added organizer helper extra line@example.org to tournament 42"
    ]
