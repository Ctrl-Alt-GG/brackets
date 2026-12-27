import logging
import os
import re
from enum import StrEnum
from typing import Annotated, Any
from urllib.parse import urlsplit

from pydantic import Field, PostgresDsn, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from bracket.utils.security import validate_password_strength

_SAFE_HTTP_URL = re.compile(r"^https?://[A-Za-z0-9._:\[\]-]+(/[A-Za-z0-9/_.-]*)?$")
_SAFE_API_PREFIX = re.compile(r"^(/[A-Za-z0-9_-]+)*$")


def _validate_http_base_url(name: str, url: str) -> None:
    parsed = urlsplit(url)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or not _SAFE_HTTP_URL.fullmatch(url)
    ):
        raise ValueError(
            f"{name} must be a clean http(s) URL without credentials, query, fragment, or quotes"
        )


class Environment(StrEnum):
    PRODUCTION = "PRODUCTION"
    DEVELOPMENT = "DEVELOPMENT"

    def get_log_level(self) -> int:
        return {
            Environment.DEVELOPMENT: logging.DEBUG,
            Environment.PRODUCTION: logging.INFO,
        }[self]


class Config(BaseSettings):
    # `enable_decoding=False` keeps pydantic-settings from JSON-decoding complex fields such as
    # `cors_origins`, so the `mode="before"` validator below receives the raw comma-separated
    # string that operators actually put in the env file.
    model_config = SettingsConfigDict(enable_decoding=False)

    admin_email: str | None = None
    admin_password: SecretStr | None = None
    # Open tournaments are public, so anyone who can create an account can publish on the home
    # page. Self-service signup is therefore something an operator turns on, not off.
    allow_user_registration: bool = False
    base_url: str = "http://localhost:8400"
    cors_origin_regex: str = ""
    cors_origins: list[str] = Field(default_factory=list)
    cors_allow_credentials: bool = False
    jwt_secret: SecretStr
    jwt_audience: str = "bracket-api"
    jwt_issuer: str | None = None
    # A session is renewed while it is used, so this is how long an organizer can be away
    # before they have to sign in again: long enough for an event day.
    access_token_expire_minutes: int = 12 * 60
    auto_run_migrations: bool = True
    pg_dsn: PostgresDsn
    # Per-worker connection pool bounds: 4 workers x (5 + 5) = 40 max connections.
    db_pool_size: int = 5
    db_max_overflow: int = 5
    api_prefix: str = ""
    rate_limit_storage_uri: str = "memory://"
    # Optional shared response cache URI (defaults to `rate_limit_storage_uri`).
    cache_storage_uri: str | None = None
    upload_dir: str = "uploads"
    upload_max_bytes: int = 2 * 1024 * 1024
    # The secret that MatchZy servers' credentials are derived from. Only needed to enable MatchZy.
    matchzy_key_secret: SecretStr | None = None
    # Where game servers reach the API, when not at `base_url`.
    matchzy_base_url: str | None = None

    def is_cors_enabled(self) -> bool:
        return bool(self.cors_origins or self.cors_origin_regex)

    @field_validator(
        "admin_password",
        "cache_storage_uri",
        "matchzy_key_secret",
        "matchzy_base_url",
        mode="before",
    )
    @classmethod
    def unset_when_empty(cls, value: Any) -> Any:
        """An empty value, as Compose passes an optional variable that isn't set, is no value."""
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def validate_cors_origins(cls, value: Any) -> list[str]:
        if value is None:
            return []

        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped == "*":
                raise ValueError("CORS_ORIGINS must be an explicit allowlist, not `*`")
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]

        if isinstance(value, list):
            origins = [str(origin).strip() for origin in value if str(origin).strip()]
            if any(origin == "*" for origin in origins):
                raise ValueError("CORS_ORIGINS must be an explicit allowlist, not `*`")
            return origins

        raise TypeError("CORS_ORIGINS must be a comma-separated string or list of origins")

    @model_validator(mode="after")
    def validate_security_settings(self) -> "Config":
        if len(self.jwt_secret.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters long")

        _validate_http_base_url("BASE_URL", self.base_url)
        if self.matchzy_base_url is not None:
            _validate_http_base_url("MATCHZY_BASE_URL", self.matchzy_base_url)

        if not _SAFE_API_PREFIX.fullmatch(self.api_prefix):
            raise ValueError("API_PREFIX must be empty or slash-prefixed URL path segments")

        if self.cors_origin_regex:
            try:
                re.compile(self.cors_origin_regex)
            except re.error as exc:
                raise ValueError(f"CORS_ORIGIN_REGEX is not a valid regex: {exc}") from exc

        if self.admin_password is not None:
            validate_password_strength(self.admin_password.get_secret_value())

        if self.cors_allow_credentials and not self.is_cors_enabled():
            raise ValueError("Credentialed CORS requires an explicit origin allowlist or regex")

        if self.jwt_issuer is None:
            self.jwt_issuer = self.base_url.rstrip("/")

        if self.access_token_expire_minutes < 5:
            raise ValueError("ACCESS_TOKEN_EXPIRE_MINUTES must be at least 5 minutes")

        if self.db_pool_size < 1:
            raise ValueError("DB_POOL_SIZE must be at least 1")

        if self.db_max_overflow < 0:
            raise ValueError("DB_MAX_OVERFLOW must not be negative")

        if self.upload_max_bytes <= 0:
            raise ValueError("UPLOAD_MAX_BYTES must be greater than zero")

        if (
            self.matchzy_key_secret is not None
            and len(self.matchzy_key_secret.get_secret_value()) < 32
        ):
            raise ValueError("MATCHZY_KEY_SECRET must be at least 32 characters long")

        return self


class DevelopmentConfig(Config):
    admin_email: Annotated[str | None, Field("test@example.org")]
    allow_user_registration: Annotated[bool, Field(True)]
    cors_origin_regex: Annotated[str, Field(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$")]
    pg_dsn: PostgresDsn = PostgresDsn("postgresql://user:pass@localhost:5432/db")

    model_config = SettingsConfigDict(env_file="dev.env")


class ProductionConfig(Config):
    model_config = SettingsConfigDict(env_file="prod.env")


# Production unless told otherwise: forgetting the variable must not switch off the security
# headers, the secure cookie and the shared rate limits.
environment = Environment(os.getenv("ENVIRONMENT", "PRODUCTION").upper())
config: Config

match environment:
    case Environment.DEVELOPMENT:
        config = DevelopmentConfig()  # type: ignore[call-arg]
    case Environment.PRODUCTION:
        config = ProductionConfig()  # type: ignore[call-arg]

if environment is Environment.PRODUCTION and config.rate_limit_storage_uri == "memory://":
    raise RuntimeError(
        "RATE_LIMIT_STORAGE_URI must use a shared backend in production; "
        "memory:// is not sufficient"
    )
