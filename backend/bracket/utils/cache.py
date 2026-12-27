"""
Shared response cache backed by Redis in production and in-process memory in development/tests.

All four Uvicorn workers share one Redis cache so polling clients never observe split-brain
snapshots across workers. Mutations record affected tournament IDs on the session, and
`bracket.database.session_scope` invalidates their cache keys right after the transaction commits.
"""

from collections.abc import Iterable

from cashews import Cache
from sqlalchemy.ext.asyncio import AsyncSession

from bracket.config import config
from bracket.utils.id_types import TournamentId
from bracket.utils.logging import logger

_DIRTY_TOURNAMENTS = "dirty_tournaments"
CACHE_PREFIX = "bracket:cache:"

cache = Cache()


def _cache_backend_uri() -> str:
    uri = config.cache_storage_uri or config.rate_limit_storage_uri
    if uri.startswith("memory://"):
        return "mem://"
    return uri


def setup_cache() -> None:
    """Configure the shared cache backend from application settings."""
    uri = _cache_backend_uri()
    # Cached responses are pre-encoded UTF-8 JSON bytes (`bytes`), never arbitrary Python objects.
    # `pickle_type="null"` disables `pickle.loads()` completely even if Redis is untrusted.
    if uri.startswith(("redis://", "rediss://")):
        cache.setup(
            uri,
            suppress=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
            pickle_type="null",
            check_repr=False,
        )
    else:
        cache.setup(uri, size=512, pickle_type="null", check_repr=False)


setup_cache()


async def close_cache() -> None:
    await cache.close()


def dirty_tournaments(session: AsyncSession) -> set[TournamentId]:
    """Tournament IDs whose cached responses should be invalidated once `session` commits."""
    dirty: set[TournamentId] = session.info.setdefault(_DIRTY_TOURNAMENTS, set())
    return dirty


def mark_tournament_dirty(session: AsyncSession, tournament_id: TournamentId) -> None:
    dirty_tournaments(session).add(tournament_id)


def mark_tournaments_dirty(session: AsyncSession, tournament_ids: Iterable[TournamentId]) -> None:
    dirty_tournaments(session).update(tournament_ids)


async def invalidate_tournament_cache(tournament_id: TournamentId) -> None:
    """Drop cached details, scoreboards, and player stats for one tournament."""
    try:
        await cache.delete(f"{CACHE_PREFIX}tournament:details:{tournament_id}")
        await cache.delete_match(f"{CACHE_PREFIX}tournament:{tournament_id}:*")
    except Exception:
        logger.warning("Failed to invalidate cache for tournament %s", tournament_id, exc_info=True)


async def invalidate_tournaments_cache(tournament_ids: Iterable[TournamentId]) -> None:
    for tournament_id in tournament_ids:
        await invalidate_tournament_cache(tournament_id)
