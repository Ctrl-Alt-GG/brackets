from time import monotonic

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from bracket.utils.logging import log_value, logger

# Log at most once per interval per untrusted source IP so a single stray header cannot permanently
# mute warnings for a real misconfigured reverse proxy, while floods cannot spam logs.
WARNING_COOLDOWN_SECONDS = 300.0
MAX_TRACKED_SOURCES = 1024


class UntrustedProxyWarning:
    """
    Logs a rate-limited warning per source IP when a request carries `X-Forwarded-For` from an
    address that `FORWARDED_ALLOW_IPS` doesn't list.

    uvicorn takes the client's address from `X-Forwarded-For` only when the request comes from a
    trusted proxy, and then the address is one of the header's entries. A request that has the
    header but none of its addresses came from a proxy whose header was ignored: every client
    then seems to have the proxy's address and shares its rate limits, so one client can lock all
    organizers out of logging in.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._last_warned: dict[str, float] = {}

    def _should_warn(self, source_ip: str) -> bool:
        now = monotonic()
        previous = self._last_warned.get(source_ip)
        if previous is not None and now - previous < WARNING_COOLDOWN_SECONDS:
            return False
        if len(self._last_warned) >= MAX_TRACKED_SOURCES:
            cutoff = now - WARNING_COOLDOWN_SECONDS
            self._last_warned = {ip: ts for ip, ts in self._last_warned.items() if ts >= cutoff}
            if len(self._last_warned) >= MAX_TRACKED_SOURCES:
                self._last_warned.clear()
        self._last_warned[source_ip] = now
        return True

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            forwarded_for = Headers(scope=scope).get("x-forwarded-for")
            client = scope.get("client")
            if (
                forwarded_for is not None
                and client is not None
                and client[0] not in {address.strip() for address in forwarded_for.split(",")}
                and self._should_warn(client[0])
            ):
                logger.warning(
                    "Ignoring X-Forwarded-For from %s, which FORWARDED_ALLOW_IPS doesn't list. "
                    "Every client behind that proxy shares one rate limit. See 'Reverse proxy' "
                    "in the README.",
                    log_value(client[0]),
                )

        await self.app(scope, receive, send)
