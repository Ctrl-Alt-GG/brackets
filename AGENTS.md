# AGENTS.md: Ctrl-Alt-GG Bracket

> Canonical guide for AI coding agents and contributors working on this repository.
> Read `README.md` for operator deployment and user-facing feature notes.

## 1. What this repo is

The **tournament bracket and operations application** of the Ctrl-Alt-GG LAN community,
hosted at <https://bracket.ctrl-alt-gg.hu>. Forked from `evroon/bracket` and maintained
for our own LAN events.

Stack: FastAPI + SQLAlchemy Async + Alembic + PostgreSQL + Redis backend (`backend/`),
MatchZy CS2 game-server integration, and React 19 + TypeScript + Vite + Tailwind CSS v4 +
daisyUI v5 SPA (`frontend/`) served behind nginx. Bilingual in English (`en`) and
Hungarian (`hu`).

## 2. Source of truth for the stack

Do not hard-code versions or commands in docs or code. Read them from:

| Fact | Pinned in |
| --- | --- |
| Python dependencies, Ruff, Mypy, Pytest config | `backend/pyproject.toml`, `backend/uv.lock` |
| Backend runtime image, workers, `.mo` compilation | `backend/Dockerfile` |
| Frontend Node version and pnpm packageManager | `frontend/.nvmrc`, `frontend/package.json` |
| Frontend dependencies and scripts | `frontend/package.json`, `frontend/pnpm-lock.yaml` |
| Frontend runtime image, nginx, runtime config validation | `frontend/Dockerfile`, `frontend/docker-entrypoint.d/05-bracket-runtime-config.envsh` |
| Production Compose topology (Postgres, Redis, security) | `docker-compose.yml` |
| Runtime settings and defaults | `backend/bracket/config.py` |
| CI checks and GHCR release gates | `.github/workflows/static-checks.yml`, `.github/workflows/publish.yml` |

If a change contradicts any of these files, update the pinned source.

## 3. Repository shape and layering

Backend (`backend/bracket/`):

- `orm/`: SQLAlchemy async models (`Base`, explicit eager loading, no lazy IO).
- `sql/`: repository queries taking an `AsyncSession` and returning Pydantic models from `models/db/`.
- `models/`: shared enums, problem payloads (`problems.py`), and API response/body schemas (`models/db/`).
- `logic/`: domain commands, scheduling, standings replay, MatchZy config/stats, and `TournamentGraph` (keeps slot references in stage items and matches aligned).
- `routes/`: HTTP handlers that enforce authentication/authorization via `routes/access.py` and call `logic/`.
- `utils/`: shared cache (`cache.py`), ASGI request-size limits (`request_size.py`), rate limiting (`rate_limit.py`), i18n (`i18n.py`), Pillow image normalization (`uploads.py`), and proxy header checks (`proxy_headers.py`).
- `alembic/`: database migrations. Never use raw `sqlalchemy.text` outside `alembic/` and `tests/integration_tests/index_lookup_test.py` (enforced by Ruff).

Frontend (`frontend/src/`):

- `openapi/`: generated Fetch client and TypeScript types (`@hey-api/openapi-ts`). Never hand-edit.
- `app/`: routing (`app.tsx`), API client wiring (`api.ts`, `query-client.ts`), locales (`locales.ts`, `organizer-locales.ts`), declarative bracket model and viewer (`bracket-adapter.ts`, `components/bracket-viewer.tsx`), pages (`pages/`), sections (`sections/`), and reusable controls (`ui.tsx`, `confirm.tsx`).
- `styles.css`: Tailwind v4 + daisyUI v5 theme using self-hosted `Inter` and `JetBrains Mono`.

## 4. Concurrency, transactions, and caching invariants

- **Read vs write transactions** (`backend/bracket/database.py`): GET, HEAD, and OPTIONS requests run in read-only `REPEATABLE READ` transactions; mutating commands run in `READ COMMITTED` and commit before responding. Connection pooling enables `pool_pre_ping=True` with bounded `DB_POOL_SIZE` and `DB_MAX_OVERFLOW`.
- **Lock ordering**:
  - Tournament commands lock the tournament (`SELECT ... FOR UPDATE`) before verifying organizer access.
  - Commands that sync tournament lineups from rosters lock tournaments before teams.
  - Global roster updates (`logic/participation.py`) are the one exception: they lock the team first, then its open tournaments in ascending ID order.
  - Bulk player creation acquires sorted PostgreSQL transaction advisory locks per lowercase player name to prevent duplicate inserts under concurrency.
  - Logo updates lock the owning team or tournament row before swapping `logo_path` so concurrent uploads cannot orphan files.
- **Shared Redis cache** (`backend/bracket/utils/cache.py`): All four Uvicorn workers share one `cashews` cache (`CACHE_STORAGE_URI`, defaulting to `RATE_LIMIT_STORAGE_URI`; `mem://` in dev/tests). Mutations call `mark_tournament_dirty(session, tournament_id)` or `mark_tournaments_dirty(...)`, and `session_scope` invalidates the tournament's details, scoreboard, and player-stats keys right after commit.
- **Decimal precision**: Ranking rules and stage-slot points use PostgreSQL `NUMERIC` and Python `Decimal` with at most six decimal places.

## 5. Authorization and security invariants

- **Shared players and teams**: Players and teams referenced by any open or archived tournament cannot be deleted (`ON DELETE RESTRICT` on `tournament_players.player_id` protects frozen archived lineups). Editing a player or team participating in open tournaments (including SteamID edits or logo uploads) requires being an organizer of every open tournament they play in.
- **Request-body limits**: `RequestSizeLimitMiddleware` enforces per-path body ceilings at the ASGI boundary before multipart or JSON parsing runs (including `/logo` and `/matchzy/stats` routes).
- **Logo uploads**: `normalize_image` restricts Pillow decoders to PNG and JPEG (`formats=["PNG", "JPEG"]`), enforces pixel/dimension bounds, transposes EXIF orientation, thumbnails to 512 px, and copies raw pixels into a fresh image so EXIF/GPS, ICC, and text metadata are stripped completely. Served with `Cache-Control: public, max-age=31536000, immutable`.
- **CSRF and auth**: `get_credentials` never falls back to the session cookie when an `Authorization` header is present. Cross-site login checks validate `Origin` strictly against `BASE_URL`, `CORS_ORIGINS`, and `CORS_ORIGIN_REGEX` (never the unvalidated `Host` header).
- **MatchZy stats CSV**: Reject malformed integers cleanly as `StatsFileError` (HTTP 400), never raw `ValueError` (HTTP 500).
- **Secrets**: `JWT_SECRET`, `ADMIN_PASSWORD`, and `MATCHZY_KEY_SECRET` are `SecretStr`. `ProductionConfig` requires explicit `PG_DSN` and non-memory `RATE_LIMIT_STORAGE_URI`.

## 6. OpenAPI and i18n workflows

- **After changing any backend route or Pydantic model**:
  1. `cd backend && ENVIRONMENT=DEVELOPMENT JWT_SECRET=dev-secret-at-least-32-characters-long PG_DSN=postgresql://bracket:bracket@127.0.0.1:5432/bracket_dev uv run python cli.py generate-openapi`
  2. `cd frontend && pnpm openapi-ts`
  A backend unit test fails if `backend/openapi/openapi.json` drifts from the code.
- **Backend i18n**: Wrap user-facing backend strings in `gettext` / `ngettext` (`bracket/utils/i18n.py`). Add Hungarian entries to `backend/bracket/locale/hu/LC_MESSAGES/messages.po` and compile the binary catalog:
  ```bash
  cd backend && uv run pybabel compile -d bracket/locale -D messages
  ```
  `backend/Dockerfile` compiles `messages.po` to `messages.mo` at build time so production needs no runtime PO parser. `tests/unit_tests/i18n_test.py` enforces 100% parity (no missing or unused entries).
- **Frontend i18n**: Put public strings in `frontend/src/app/locales.ts` and organizer-only strings in `frontend/src/app/organizer-locales.ts`, keeping Hungarian and English keys identical.

## 7. Running checks and tests

Backend (`cd backend`, requires PostgreSQL role with `CREATEDB`):

```bash
uv run ruff format --check .
uv run ruff check .
uv run mypy bracket tests
ENVIRONMENT=DEVELOPMENT JWT_SECRET=... PG_DSN=... uv run pytest tests/migration_tests
ENVIRONMENT=DEVELOPMENT JWT_SECRET=... PG_DSN=... uv run pytest tests/unit_tests tests/integration_tests
```

Frontend (`cd frontend`):

```bash
pnpm run test          # tsc + oxlint + oxfmt --check + vitest
pnpm run test:browser  # Playwright UI and concurrency regressions (mocked API)
pnpm run test:smoke    # Playwright smoke suite against live FastAPI + Postgres
pnpm run test:image    # Playwright suite against built nginx frontend image
pnpm run build         # Vite production bundle
```

## 8. Prose and UI style rules

- Never use em dashes, en dashes, ellipsis characters, curly quotes, or non-breaking spaces in UI copy, docs, i18n catalogs, comments, or commit messages. Use straight `'` and `"`, plain `-` for ranges/scores, and `...` for ellipsis.
- Write clear, direct Hungarian (informal *te*) and English.
- Keep the frontend operational and crisp: `Inter` for UI, `JetBrains Mono` (`tabular-nums`) for scores, clocks, and console commands, `8px-12px` radii, solid surfaces without glass blur chrome, and WCAG AA contrast (`>= text-base-content/75` for secondary copy).
- Keep `<Modal>` idempotent under React 19 `<StrictMode>` (`if (open && !node.open) node.showModal()`) and keep `<Disclosure>` lazy-mounted without breaking `#hash` deep links or manual toggle sync.

## 9. Do-not-touch list

- `frontend/src/openapi/**`: generated by `pnpm openapi-ts`.
- `frontend/dist/**`, `frontend/node_modules/**`, `frontend/test-results/**`.
- `backend/.venv/**`, `backend/.mypy_cache/**`, `backend/.pytest_cache/**`.
- `backend/tests/migration_tests/assets/**`: frozen schema baseline for migration verification.
