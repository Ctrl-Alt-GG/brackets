"""
ASGI middleware that enforces request-body size ceilings before multipart or JSON parsing runs.

Starlette parses multipart bodies before route handlers execute and spools uploads above 1 MiB to
`/tmp`. Enforcing the limit at the ASGI boundary guarantees every route, including team and
tournament logo uploads, rejects oversized bodies with HTTP 413 as chunks arrive instead of
exhausting container memory.
"""

from starlette import status
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from bracket.config import config
from bracket.logic.matchzy.stats_file import MAX_FILE_BYTES
from bracket.models.problems import Problem, ProblemCode
from bracket.utils.i18n import gettext

# MatchZy statistics CSV plus form fields and multipart framing.
MAX_MATCHZY_REQUEST_BYTES = MAX_FILE_BYTES + 16 * 1024
# Multipart framing overhead above `config.upload_max_bytes` for logo uploads.
LOGO_MULTIPART_OVERHEAD_BYTES = 64 * 1024
# Ceiling for standard JSON/form requests (plenty for bulk player/team imports).
DEFAULT_MAX_REQUEST_BYTES = 1024 * 1024


class _BodyTooLarge(Exception):
    def __init__(self, max_bytes: int) -> None:
        super().__init__(max_bytes)
        self.max_bytes = max_bytes


def max_request_bytes_for_path(path: str) -> int:
    """The body-size ceiling for `path`, stripping any configured API prefix."""
    stripped = path.removeprefix(config.api_prefix) if config.api_prefix else path
    if stripped.endswith(("/matchzy/stats", "/matchzy/confirm")):
        return MAX_MATCHZY_REQUEST_BYTES
    if stripped.endswith("/logo"):
        return config.upload_max_bytes + LOGO_MULTIPART_OVERHEAD_BYTES
    return DEFAULT_MAX_REQUEST_BYTES


def _too_large_response(max_bytes: int) -> JSONResponse:
    problem = Problem(
        code=ProblemCode.FILE_TOO_LARGE,
        message=gettext(
            "The request is larger than the {size} KiB this accepts.", size=max_bytes // 1024
        ),
    )
    return JSONResponse(
        {"detail": problem.model_dump(mode="json")},
        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
    )


class RequestSizeLimitMiddleware:
    """Rejects HTTP request bodies exceeding the path's byte ceiling while they stream in."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        max_bytes = max_request_bytes_for_path(scope["path"])
        announced = Headers(scope=scope).get("content-length")
        if announced is not None and announced.isdigit() and int(announced) > max_bytes:
            await _too_large_response(max_bytes)(scope, receive, send)
            return

        received = 0
        response_started = False

        async def counting_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > max_bytes:
                    raise _BodyTooLarge(max_bytes)
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except _BodyTooLarge as exc:
            if not response_started:
                await _too_large_response(exc.max_bytes)(scope, receive, send)
