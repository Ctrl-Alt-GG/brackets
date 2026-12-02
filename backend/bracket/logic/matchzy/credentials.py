"""
The credentials of a tournament's game servers.

They are derived, not stored: an HMAC-SHA256 with `MATCHZY_KEY_SECRET` of what they are for, the
tournament, and its `key_generation`, a random value that every enabling and every rotation of
MatchZy replaces. A new generation therefore revokes every credential at once, also those of a
tournament whose settings were deleted and created again.

Two kinds exist, for different authority:

- a config token lets a server read one issued config, and includes its run id;
- the upload key lets a server send statistics files for any of the tournament's runs.

Neither can change a result.
"""

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from typing import Self

from fastapi import HTTPException
from starlette import status

from bracket.config import config
from bracket.sql.matchzy import StoredSettings
from bracket.utils.i18n import gettext
from bracket.utils.id_types import TournamentId

GENERATION_BYTES = 32


def new_generation() -> bytes:
    return secrets.token_bytes(GENERATION_BYTES)


def is_configured() -> bool:
    return config.matchzy_key_secret is not None


def check_configured() -> None:
    if not is_configured():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=gettext(
                "MatchZy can't be enabled on this server: its operator hasn't set "
                "MATCHZY_KEY_SECRET."
            ),
        )


@dataclass(frozen=True, slots=True)
class ServerCredentials:
    """The credentials of a tournament's servers, as its current key generation derives them."""

    tournament_id: TournamentId
    generation: bytes

    @classmethod
    def of(cls, settings: StoredSettings) -> Self | None:
        """`None` while MatchZy is disabled, or on an API whose operator hasn't set the secret."""
        if settings.key_generation is None or not is_configured():
            return None
        return cls(settings.tournament_id, settings.key_generation)

    def _derive(self, purpose: str, *run: int) -> str:
        assert config.matchzy_key_secret is not None
        # A JSON array keeps the inputs apart: no two different inputs give the same message.
        message = json.dumps(
            [purpose, self.tournament_id, self.generation.hex(), *run], separators=(",", ":")
        )
        digest = hmac.new(
            config.matchzy_key_secret.get_secret_value().encode(), message.encode(), hashlib.sha256
        ).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()

    def config_token(self, run_id: int) -> str:
        return self._derive("config", run_id)

    @property
    def upload_key(self) -> str:
        return self._derive("stats-upload")

    def accepts_config_token(self, run_id: int, token: str) -> bool:
        return _same(self.config_token(run_id), token)

    def accepts_upload_key(self, key: str) -> bool:
        return _same(self.upload_key, key)


def _same(expected: str, given: str) -> bool:
    """Compared in constant time, so that the answer's timing doesn't give the key away."""
    return hmac.compare_digest(expected.encode(), given.encode())
