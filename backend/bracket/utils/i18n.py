"""
The API's messages in the language a request asks for with `Accept-Language`: Hungarian or
English. The frontend asks for the language of the page. Clients that don't ask get English.

The Hungarian source texts live in `bracket/locale/hu/LC_MESSAGES/messages.po` and are compiled
to `messages.mo` at build time so workers load binary catalogs directly via stdlib `gettext`.
"""

import re
from contextvars import ContextVar
from gettext import GNUTranslations, NullTranslations
from pathlib import Path

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

LOCALE_DIR = Path(__file__).parent.parent / "locale"
DEFAULT_LANGUAGE = "en"


def catalog_path(language: str) -> Path:
    return LOCALE_DIR / language / "LC_MESSAGES" / "messages.po"


def compiled_catalog_path(language: str) -> Path:
    return LOCALE_DIR / language / "LC_MESSAGES" / "messages.mo"


def _load(language: str) -> GNUTranslations:
    mo_path = compiled_catalog_path(language)
    if not mo_path.exists():
        raise FileNotFoundError(
            f"Compiled translation catalog missing: {mo_path}. "
            "Run `uv run pybabel compile -d bracket/locale -D messages`."
        )
    with mo_path.open("rb") as handle:
        return GNUTranslations(handle)


def reload_translations() -> None:
    """Reload compiled translation catalogs from disk (used after compiling in dev/tests)."""
    TRANSLATIONS["hu"] = _load("hu")


TRANSLATIONS: dict[str, NullTranslations] = {
    # The messages are written in English.
    DEFAULT_LANGUAGE: NullTranslations(),
    "hu": _load("hu"),
}

_translations: ContextVar[NullTranslations] = ContextVar(
    "translations", default=TRANSLATIONS[DEFAULT_LANGUAGE]
)


def negotiate_language(accept_language: str | None) -> str:
    """Pick the supported API language (`en` or `hu`) with highest `Accept-Language` priority."""
    best_language = DEFAULT_LANGUAGE
    best_weight = 0.0
    for entry in (accept_language or "").split(","):
        tag, _, params = entry.partition(";")
        language = tag.strip().split("-")[0].lower()
        if language not in TRANSLATIONS:
            continue
        weight = 1.0
        for param in params.split(";"):
            key, eq, raw = param.partition("=")
            if eq and key.strip().lower() == "q":
                try:
                    weight = float(raw.strip())
                except ValueError:
                    weight = 0.0
        if weight > best_weight:
            best_weight = weight
            best_language = language
    return best_language


def use_language(language: str) -> None:
    """Translates the messages of the current request, or test, into `language`."""
    _translations.set(TRANSLATIONS[language])


class LanguageMiddleware:
    """Gives each request its messages in the language it asks for."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Every request runs in a context of its own, so the language stays with this request.
        # It is not reset afterwards, so that the handler of an unexpected error, which runs
        # outside the middlewares, answers in it too.
        use_language(negotiate_language(Headers(scope=scope).get("accept-language")))

        async def send_with_vary(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).add_vary_header("Accept-Language")
            await send(message)

        await self.app(scope, receive, send_with_vary)


def gettext(message: str, **values: object) -> str:
    """`message` in the request's language, with its `{name}` parts filled from `values`."""
    translated = _translations.get().gettext(message)
    return translated.format(**values) if values else translated


def ngettext(singular: str, plural: str, count: int, **values: object) -> str:
    """Like `gettext`, in the form for `count`, which fills in `{count}`."""
    return _translations.get().ngettext(singular, plural, count).format(count=count, **values)


def gettext_noop(message: str) -> str:
    """Marks a message that is translated later, where it is used, with `gettext(message)`."""
    return message


# The API names the rounds it creates "Round 01" and so on, and a new stage "Stage". Those names
# are stored, and shown in the language of the request.
_GENERATED_ROUND_NAME = re.compile(r"^Round (\d+)$")
DEFAULT_STAGE_NAME = gettext_noop("Stage")


def round_label(name: str) -> str:
    if (generated := _GENERATED_ROUND_NAME.match(name)) is None:
        return name
    return gettext("Round {padded}", number=int(generated[1]), padded=generated[1])


def stage_label(name: str) -> str:
    return gettext(DEFAULT_STAGE_NAME) if name == DEFAULT_STAGE_NAME else name
