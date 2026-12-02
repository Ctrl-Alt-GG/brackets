"""
Routes that refuse a request body above a size while it arrives.

Starlette parses a multipart body before the route runs, and keeps uploaded files in memory only up
to a megabyte before it writes them to disk. A route of this class counts the body as it is
received, and refuses it with 413 as soon as it is too large, so that an oversized upload is never
stored or parsed. A `Content-Length` that announces too much is refused before reading anything.
"""

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import HTTPException
from fastapi.routing import APIRoute
from starlette import status
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import Message

from bracket.models.problems import Problem, ProblemCode, problem_exception
from bracket.utils.i18n import gettext


def too_large(max_bytes: int) -> HTTPException:
    return problem_exception(
        status.HTTP_413_CONTENT_TOO_LARGE,
        Problem(
            code=ProblemCode.FILE_TOO_LARGE,
            message=gettext(
                "The request is larger than the {size} KiB this accepts.", size=max_bytes // 1024
            ),
        ),
    )


def bounded_body_route(max_bytes: int) -> type[APIRoute]:
    """An `APIRoute` class whose requests can carry a body of at most `max_bytes`."""

    class BoundedBodyRoute(APIRoute):
        def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
            handler = super().get_route_handler()

            async def bounded_handler(request: Request) -> Response:
                announced = request.headers.get("content-length")
                if announced is not None and announced.isdigit() and int(announced) > max_bytes:
                    raise too_large(max_bytes)
                received = 0
                receive = request.receive

                async def counting_receive() -> Message:
                    nonlocal received
                    message = await receive()
                    if message["type"] == "http.request":
                        received += len(message.get("body", b""))
                        if received > max_bytes:
                            raise too_large(max_bytes)
                    return message

                return await handler(Request(request.scope, counting_receive))

            return bounded_handler

    return BoundedBodyRoute
