FROM python:3.15-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_NO_CACHE=1

WORKDIR /build

RUN apt-get update \
    && apt-get install --yes --no-install-recommends cargo gcc libc6-dev rustc \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --no-cache-dir uv==0.11.32

COPY pyproject.toml uv.lock ./
COPY bracket/locale ./bracket/locale
RUN uv export --frozen --no-dev --no-emit-project --output-file /tmp/requirements.txt \
    && PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 uv pip install --prefix /install --require-hashes --no-cache \
        --python /usr/local/bin/python --requirement /tmp/requirements.txt \
    && uv sync --frozen --only-group dev --no-install-project \
    && .venv/bin/pybabel compile --directory bracket/locale --domain messages

FROM python:3.15-slim

LABEL org.opencontainers.image.description="Bracket backend for the Ctrl-Alt-GG LAN tournament system: FastAPI application with Alembic migrations."

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_NO_CACHE=1

WORKDIR /app

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

COPY --from=builder /install /usr/local

# The code stays owned by root, so the app can't modify it. Uploaded logos are its only writes.
COPY alembic.ini cli.py ./
COPY alembic ./alembic
COPY bracket ./bracket
COPY --from=builder /build/bracket/locale/hu/LC_MESSAGES/messages.mo ./bracket/locale/hu/LC_MESSAGES/messages.mo
COPY openapi ./openapi
RUN install --directory --owner=10001 --group=10001 uploads

USER 10001:10001
EXPOSE 8400

# Worker processes, which uvicorn reads from WEB_CONCURRENCY: while one of them works out a long
# answer, the others keep serving. They share rate limits and response caches through Redis.
ENV WEB_CONCURRENCY=4

# uvicorn trusts the `X-Forwarded-For` of the proxies listed in `FORWARDED_ALLOW_IPS`.
CMD ["uvicorn", "bracket.app:app", "--host", "0.0.0.0", "--port", "8400", "--no-server-header"]
