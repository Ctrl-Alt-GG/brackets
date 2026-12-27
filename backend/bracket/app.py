from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from secure import (
    ContentSecurityPolicy,
    PermissionsPolicy,
    ReferrerPolicy,
    Secure,
    StrictTransportSecurity,
    XContentTypeOptions,
    XFrameOptions,
)
from secure.middleware import SecureASGIMiddleware
from sqlalchemy import func, select
from starlette.datastructures import MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from bracket.bootstrap import init_db_when_empty
from bracket.config import Environment, config, environment
from bracket.database import engine
from bracket.routes import (
    access,
    auth,
    internals,
    matches,
    matchzy,
    organizers,
    participation,
    players,
    rankings,
    rounds,
    stage_item_inputs,
    stage_items,
    stages,
    teams,
    tournaments,
    users,
)
from bracket.utils.alembic import alembic_run_migrations
from bracket.utils.cache import close_cache, setup_cache
from bracket.utils.i18n import LanguageMiddleware, gettext
from bracket.utils.logging import log_value, logger
from bracket.utils.proxy_headers import UntrustedProxyWarning
from bracket.utils.request_size import RequestSizeLimitMiddleware
from bracket.utils.validation_errors import explain_validation_errors

# Taken while the database is set up and migrated. Every worker process does that when it starts,
# and they start together: one of them does the work while the others wait for the lock, and then
# find nothing left to do.
DATABASE_SETUP_LOCK = 4_242_001


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    setup_cache()
    async with engine.begin() as conn:
        await conn.execute(select(func.pg_advisory_xact_lock(DATABASE_SETUP_LOCK)))
        await init_db_when_empty(conn)

        if config.auto_run_migrations:
            await conn.run_sync(alembic_run_migrations)

    if environment is Environment.PRODUCTION and not config.is_cors_enabled():
        logger.warning("It's advised to set the `CORS_ORIGINS` environment variable in production")
    if environment is Environment.PRODUCTION and config.allow_user_registration:
        logger.warning(
            "ALLOW_USER_REGISTRATION is enabled in production: anyone can create an account, "
            "publish open tournaments on the home page, and share the team and player directory"
        )

    try:
        yield
    finally:
        await close_cache()
        await engine.dispose()


routers = {
    "Auth": auth.router,
    "Internals": internals.router,
    "Matches": matches.router,
    "MatchZy": matchzy.router,
    "Organizers": organizers.router,
    "Participation": participation.router,
    "Players": players.router,
    "Rankings": rankings.router,
    "Rounds": rounds.router,
    "Stage Items": stage_items.router,
    "Stage Item Inputs": stage_item_inputs.router,
    "Stages": stages.router,
    "Teams": teams.router,
    "Tournaments": tournaments.router,
    "Users": users.router,
}

is_development = environment is Environment.DEVELOPMENT

app = FastAPI(
    title="Bracket API",
    version="1.0.0",
    lifespan=lifespan,
    summary="API of the Ctrl-Alt-GG fork of Bracket, an open source tournament system.",
    description="Everything the Bracket frontend does, it does through this API.",
    license_info={
        "name": "AGPL-3.0",
        "url": "https://www.gnu.org/licenses/agpl-3.0.en.html",
    },
    # The interactive docs load Swagger UI and ReDoc from a CDN, which the production security
    # headers don't allow, so only development serves them.
    openapi_url="/openapi.json" if is_development else None,
    dependencies=[Depends(access.protect_session_from_csrf)],
)


class DefaultCacheControlMiddleware:
    """Ensure API responses default to `Cache-Control: no-store` unless explicitly set."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_cache_control(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if "cache-control" not in headers:
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_with_cache_control)


app.add_middleware(DefaultCacheControlMiddleware)
app.add_middleware(UntrustedProxyWarning)
# Inside `LanguageMiddleware` so 413 responses are localized in the request's language.
app.add_middleware(RequestSizeLimitMiddleware)
# Outside the routes' error handling, so that their messages are in the language of the request.
app.add_middleware(LanguageMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.cors_origins,
    allow_origin_regex=config.cors_origin_regex or None,
    allow_credentials=config.cors_allow_credentials,
    allow_methods=["GET", "HEAD", "OPTIONS", "POST", "PUT", "DELETE"],
    allow_headers=[
        "Accept",
        "Accept-Language",
        "Authorization",
        "Content-Type",
        "X-Requested-With",
    ],
)


app.add_middleware(
    SecureASGIMiddleware,
    secure=Secure(
        # The API only answers with JSON and uploaded images, so nothing may load or frame it.
        # Development leaves it out, so that the interactive docs work.
        csp=(
            None
            if is_development
            else ContentSecurityPolicy().default_src("'none'").frame_ancestors("'none'")
        ),
        hsts=(
            None
            if is_development
            else StrictTransportSecurity().max_age(31536000).include_subdomains()
        ),
        permissions=PermissionsPolicy().camera().geolocation().microphone(),
        referrer=ReferrerPolicy().no_referrer(),
        xcto=XContentTypeOptions().nosniff(),
        xfo=XFrameOptions().deny(),
    ),
)


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception(
        "Unhandled request error for %s %s",
        log_value(request.method),
        log_value(request.url.path),
        exc_info=exc,
    )
    return JSONResponse({"detail": gettext("Internal server error")}, status_code=500)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """FastAPI's answer to a request that fails its checks, in the language of the request."""
    return JSONResponse(
        {"detail": jsonable_encoder(explain_validation_errors(exc.errors()))}, status_code=422
    )


for tag, router in routers.items():
    assert router.prefix == config.api_prefix, f"Prefix not set on router with tag `{tag}`"
    app.include_router(router, tags=[tag])
