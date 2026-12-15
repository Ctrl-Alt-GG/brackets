# Bracket (Ctrl-Alt-GG fork)

Tournament system used by the Ctrl-Alt-GG LAN community, hosted at
<https://bracket.ctrl-alt-gg.hu>.

This is a fork of [evroon/bracket](https://github.com/evroon/bracket). It tracks
upstream loosely, but the deployment, configuration defaults, and frontend
delivery have diverged, so upstream docs do not always apply here. Changes are
made for our own event, not as a general-purpose distribution.

## Layout

| Path | What it is |
| --- | --- |
| `backend/` | FastAPI application, Alembic migrations, `cli.py`, pytest suite |
| `frontend/` | React 19 + Vite SPA, served in production by nginx |
| `docker-compose.yml` | The production stack (backend, frontend, PostgreSQL, Redis) |
| `.github/workflows/static-checks.yml` | Lint, type checks and tests of both parts, on every push |
| `.github/workflows/publish.yml` | Runs the checks, then builds and pushes images to GHCR on `v*` tags |

## Deployment

Images come from GHCR and are built by the publish workflow whenever a `v*` tag
is pushed. It runs the checks first and publishes nothing when they fail:

```
ghcr.io/ctrl-alt-gg/bracket-backend:<tag>
ghcr.io/ctrl-alt-gg/bracket-frontend:<tag>
```

Compose requires these values in the environment before `docker compose up`,
`APP_IMAGE_TAG` being the tag of the release to run. `MATCHZY_KEY_SECRET`,
`MATCHZY_BASE_URL`, `BASE_URL`, `CORS_ORIGINS`, and `API_BASE_URL` are optional:

```bash
APP_IMAGE_TAG=... POSTGRES_DB=... POSTGRES_USER=... POSTGRES_PASSWORD=... \
  REDIS_PASSWORD=... JWT_SECRET=... docker compose up -d
```

Both application containers run read-only, without Linux capabilities and
without a way to gain privileges. The backend writes only to the uploads volume
and a 64 MiB `/tmp` tmpfs, the frontend's nginx only to a 64 MiB `/tmp` tmpfs
and its rendered configuration. The backend runs four worker processes by
default (`WEB_CONCURRENCY`), sharing Redis for rate limiting and response
caching so a long request doesn't hold up the others.

On startup the backend connects to the database, runs Alembic migrations
(`AUTO_RUN_MIGRATIONS`, on by default), and if the database is empty and
`ADMIN_EMAIL`/`ADMIN_PASSWORD` are set, creates the initial admin user.
Health check: `GET /api/ping`. Uploaded logos are kept in the `bracket_uploads`
volume, and Redis persists state in `bracket_redis`.

Upgrades validate existing tournament relationships and point values before changing
the schema. If an upgrade reports incompatible rows, correct the listed records in
the previous application version or database, then retry. Keep the reported migration
pending until those corrections are complete.

Logo uploads are restricted to PNG and JPEG before decoding, limited to 4 megapixels
and 4096 pixels per side, scaled down to 512 pixels, and copied into a fresh image
to strip EXIF/GPS, ICC profile, and PNG text metadata. Stored logos are served with
`Cache-Control: public, max-age=31536000, immutable` alongside cache-busting filenames.

### Accounts

Signing up is off (`ALLOW_USER_REGISTRATION`). Every open tournament is public
and listed on the home page, so with signup on, anyone can publish there.
Organizers get their account from the command line, in the backend container:

```bash
docker exec -it bracket-backend python cli.py register-user   # asks for email, name and password
docker exec -it bracket-backend python cli.py set-password    # a forgotten password
docker exec -it bracket-backend python cli.py clear-user-lock --email someone@example.org
```

- **Sharing a tournament.** The owner of a tournament adds other accounts in
  its Settings, by email. They can manage the tournament; only the owner decides
  who helps, hands the tournament over and deletes it. Nobody needs to share a
  login. An owner who leaves the organizing team makes another organizer the
  owner there.
- **Recalculating the schedule.** In Schedule, use **Recalculate times** to
  plan again after a delay or a change to another event. Renaming a team,
  stage item or tournament leaves planned times alone. Active roster changes
  still update the team's open tournaments.
- **A tournament without a reachable owner.** When the owner's account is gone
  or they can't sign in, `docker exec -it bracket-backend python cli.py
  set-tournament-owner` makes another account the owner (it asks for the
  tournament's name or id and the account's email). The previous owner stays
  on as an organizer.
- **Failed logins.** Five wrong passwords lock an account for fifteen minutes,
  but only for the client address they came from. Someone guessing from
  elsewhere doesn't lock the organizer out. `clear-user-lock` lifts a lock
  early; without `--address` it asks for the address that is locked.
- **A forgotten password.** There is no email reset. `set-password` sets a new
  one and signs the account out everywhere.

### Reverse proxy

Both containers listen on `127.0.0.1` only; a reverse proxy on the host
terminates TLS and routes `/api` to the backend (port 8400) and everything else
to the frontend (port 3000).

- **Client addresses.** Login and registration are rate limited per client IP,
  and failed logins lock an account for one address only. The backend only
  trusts `X-Forwarded-For` from the addresses in `FORWARDED_ALLOW_IPS`;
  otherwise every request seems to come from the proxy, all visitors share one
  limit, and anyone could lock an organizer out. Docker forwards the published
  ports from the network's gateway, so that is the default: `172.31.240.1`, on
  the fixed `172.31.240.0/24` subnet that `docker-compose.yml` gives the
  network. If that subnet is taken on the host, change it there and set
  `FORWARDED_ALLOW_IPS` to its gateway. The backend logs a warning when a
  request carries `X-Forwarded-For` from an address it doesn't trust.

  Don't use `*`: uvicorn then takes the left-most `X-Forwarded-For` entry, which
  the client chooses.
- **Request size.** The backend enforces request-body limits at the ASGI
  boundary before multipart or JSON parsing runs (1 MiB for standard requests,
  `UPLOAD_MAX_BYTES` plus framing for logo uploads, and 272 KiB for MatchZy
  statistics uploads), rejecting oversized bodies with HTTP 413 as they stream
  in. Also set a matching ceiling at the reverse proxy (for example nginx's
  `client_max_body_size 4m`).

## Configuration

Read from the environment by `backend/bracket/config.py`. `ENVIRONMENT` selects
the `PRODUCTION` or `DEVELOPMENT` config class, which picks up `prod.env` or
`dev.env` respectively.

| Variable | Notes |
| --- | --- |
| `ENVIRONMENT` | `PRODUCTION` (the default) / `DEVELOPMENT`. Development serves the API docs, sends no security headers and sets a cookie that works over plain HTTP, so it has to be asked for |
| `JWT_SECRET` | Required. Startup fails below 32 characters |
| `JWT_AUDIENCE` | Expected JWT `aud` claim (`bracket-api` by default) |
| `JWT_ISSUER` | Expected JWT `iss` claim (defaults to `BASE_URL`) |
| `PG_DSN` | Required in production. PostgreSQL connection string |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | Per-worker SQLAlchemy pool bounds (defaults `5` and `5`, with `pool_pre_ping` enabled) |
| `AUTO_RUN_MIGRATIONS` | Run Alembic migrations on startup (`true` by default) |
| `BASE_URL` | Public URL; also the default JWT issuer and allowed login `Origin` |
| `API_PREFIX` | `/api` in our deployment; affects every route and the static mount |
| `CORS_ORIGINS` | Comma-separated allowlist. `*` is rejected |
| `CORS_ORIGIN_REGEX` | Optional regex allowlist for CORS and login `Origin` validation |
| `CORS_ALLOW_CREDENTIALS` | Only for a frontend on another origin (see Sessions) |
| `RATE_LIMIT_STORAGE_URI` | Must not be `memory://` in production; defaults to authenticated Redis in Compose |
| `CACHE_STORAGE_URI` | Optional shared response cache backend URI (defaults to `RATE_LIMIT_STORAGE_URI`) |
| `ALLOW_USER_REGISTRATION` | Self-service signup. Off unless set (see Accounts) |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | Only used to bootstrap an empty database |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | How long a session lasts without being used. 720 (12 hours) by default, minimum 5 |
| `UPLOAD_DIR` / `UPLOAD_MAX_BYTES` | Team and tournament logo uploads (2 MiB default) |
| `MATCHZY_KEY_SECRET` | At least 32 characters. Game servers' credentials are derived from it (see MatchZy). Only needed to turn MatchZy on |
| `MATCHZY_BASE_URL` | Where game servers reach the API, if not at `BASE_URL`: the address in load commands and upload instructions |
| `FORWARDED_ALLOW_IPS` | The reverse proxy's address (see above); read by uvicorn |
| `WEB_CONCURRENCY` | Backend worker processes, 4 in the image; read by uvicorn |
| `API_BASE_URL` | Frontend container variable. Empty by default in Compose for single-origin deployments; set to origin only (`https://api.example.org`) when split |

## Local development

Backend (needs [uv](https://docs.astral.sh/uv/) and a PostgreSQL instance):

```bash
cd backend
uv sync
uv run ./cli.py create-dev-db     # seeds a database with dummy data
API_PREFIX=/api uv run uvicorn bracket.app:app --reload --port 8400
```

Set `ENVIRONMENT=DEVELOPMENT` for all of these; without it the backend runs as
in production. `DevelopmentConfig` reads `backend/dev.env`, which is not
committed. At minimum it needs `JWT_SECRET` and `PG_DSN`. The interactive API
docs (`/docs`, `/redoc`) are only served in development.

Database entities live in `backend/bracket/orm/`. Repository functions in `bracket/sql/`
use an `AsyncSession` and return the Pydantic models in `bracket/models/db/` that define
the API contract; enums and result values shared by both are in `bracket/models/`.
Commands, and the answers that combine stored data with results replayed from the
matches, are functions in `bracket/logic/`, which routes in `bracket/routes/` call once
they have checked who asks. A command that changes the loaded stage tree does so through
`TournamentGraph`, which keeps the copies of a slot in its stage item and in its matches
in agreement. Relationships require explicit eager loading.

GET, HEAD and OPTIONS requests use read-only `REPEATABLE READ` transactions, so loaded
graphs, standings and totals share a database snapshot. Commands use `READ COMMITTED` and
commit before the response is sent. A tournament command locks the tournament before it
checks access, so someone who loses access loses it once the commands already let in have
finished; changing who runs a tournament is such a command too. Commands that make lineups
follow rosters lock tournaments before teams: adding teams to a tournament or reopening it
locks those teams against changes. A roster change is the exception: it locks the team, then
the team's open tournaments by id. `bracket/logic/participation.py` explains why that can't
deadlock. Creating a tournament locks the account, so that two creations can't both take the
last place its limit of owned tournaments allows. A logo stored for a command is removed
again unless the command commits.

The cached Details loader owns its snapshot transaction. Its authorization check releases
its connection before waiting for that loader, so requests waiting on the cache do not
hold another database connection.

Ranking rules and stage-slot points use PostgreSQL `NUMERIC` and Python `Decimal`, with
six decimal places. Rule values range from -1000 to 1000; requests with greater decimal
precision are rejected.

Tests need a PostgreSQL server and a database role that may create databases. They never
change the database `PG_DSN` names: the integration tests create one of their own (one per
worker with `pytest -n`), with tables from the metadata stamped at the latest migration, and
drop it afterwards; their uploads go to a temporary directory. Migration tests likewise
create a database per test. They restore the frozen `b2e5c8d1f4a7` schema in
`backend/tests/migration_tests/assets/`, upgrade populated data to head, exercise downgrade
and re-upgrade, and compare the resulting schema with ORM metadata, including defaults.
They test empty-database bootstrap separately. CI runs these checks before the unit and
integration suite.

```bash
cd backend
ENVIRONMENT=DEVELOPMENT JWT_SECRET=... PG_DSN=... uv run pytest tests/migration_tests
ENVIRONMENT=DEVELOPMENT JWT_SECRET=... PG_DSN=... uv run pytest tests/unit_tests tests/integration_tests
```

Existing installations at `b2e5c8d1f4a7` upgrade through Alembic normally. An empty installation uses startup bootstrap because the oldest historical
migrations assume application tables already exist. After changing entities, add the
corresponding migration and run the migration suite; `alembic check` against a migrated
database checks for remaining schema differences.

Frontend:

```bash
cd frontend
corepack enable
pnpm install
pnpm dev     # on localhost; `pnpm dev --host` makes it reachable from other devices
pnpm test    # type check, lint (oxlint), formatting (oxfmt) and unit tests (vitest)
pnpm exec playwright install chromium
pnpm test:browser  # organizer workflows, concurrency, refresh failures and logout recovery
pnpm test:smoke    # against the real API, see below
pnpm test:image    # against the production image, see below
```

The browser regressions answer the page's API requests themselves. Two smaller
suites check the boundaries those answers stand in for:

- `test:smoke` starts the API (with `uv`) and the dev server, and runs login,
  ranking editing, score entry and logout against them. It needs `PG_DSN`,
  naming a database of its own that the API sets up when it is empty, and
  `JWT_SECRET`.
- `test:image` checks the production image: the runtime configuration, the
  Content-Security-Policy, deep links, caching and a bracket. Start the image
  with `API_BASE_URL` set to its own address, and point `BRACKET_IMAGE_URL` at
  it (by default `http://127.0.0.1:8080`).

The dev server forwards `/api` to the backend on port 8400, so the page and the
API share an origin, as they do in production.

After changing the API, run `uv run python cli.py generate-openapi` in `backend/`
and `pnpm openapi-ts` in `frontend/`. The export uses `/api` by default even when
the local backend's `API_PREFIX` is empty, keeping generated client names stable.

The frontend container reads the API's address from `API_BASE_URL` when it
starts. Leave it empty when the reverse proxy serves both from one origin.
Otherwise set it to the backend's **origin only**, such as
`https://api.example.org`: the client adds `/api/...` itself. The container
refuses to start with anything else, such as a value with a path or a trailing
`/`. The page and its Content-Security-Policy both use the checked value.

### API

Everything the frontend does goes through the API, so scripts and other tools can do the same.
`backend/openapi/openapi.json` describes every route and model, and a unit test fails when it falls
behind the code. Production serves neither this description nor the interactive docs: open the
file in an OpenAPI viewer, or open `http://127.0.0.1:8400/docs` while the development backend runs.

A script logs in with `POST /api/token`, sending the email as `username` and the `password` as form
fields. The answer's `access_token` is the session; send it as `Authorization: Bearer <token>`, and
reuse it, because logins are rate limited. The frontend gets a cookie instead (see Sessions).
Messages are in English, or in Hungarian for a request with `Accept-Language: hu`.

### Languages

Every page, and every message of the API, is in Hungarian and English. The page uses the language
chosen with its switch, or else the browser's, and asks the API for the same with
`Accept-Language`.

- The frontend's texts are in `frontend/src/app/locales.ts`, for the pages everyone opens, and in
  `frontend/src/app/organizer-locales.ts`, which loads with the organizer pages only.
- The API writes its messages in English, through `gettext` and `ngettext` from
  `bracket/utils/i18n.py`. Their Hungarian texts are in
  `backend/bracket/locale/hu/LC_MESSAGES/messages.po`, compiled to `messages.mo`
  at build time (`uv run pybabel compile -d bracket/locale -D messages`) and loaded
  with stdlib `gettext`. A unit test fails when a message has no Hungarian text
  there, or the catalog has one nothing uses.
- The API stores English names for what it names itself: rounds ("Round 01"), a new stage
  ("Stage") and a stage item created without a name (its format). Pages and messages show these in
  their own language; a name an organizer typed stays as it is.

### Sessions

Logging in sets an HttpOnly session cookie, so scripts on the page can't read
the token; API clients can still send it as a bearer token. The cookie is
`SameSite=Strict`, so the API must be on the same site as the frontend (for
example the same domain). If it is on another origin of that site, also set
`CORS_ALLOW_CREDENTIALS=true` next to `CORS_ORIGINS`. Requests that change
something with the cookie need an `X-Requested-With: XMLHttpRequest` header,
which other sites can't send (CSRF protection). Logging in from another site is
refused as well, so nobody can be signed in to an account they didn't choose.

A session lasts `ACCESS_TOKEN_EXPIRE_MINUTES` from when it was last used: the
cookie is renewed while the organizer works, so an event day doesn't end with a
login form. Logging out ends the session on the server too, including for a
copy of its token. Changing the password signs out every other session.

A request without a valid session answers 401, and the page asks to log in
again. A valid session that may not do something answers 403 and stays signed
in.

### Teams and players

Teams and players don't belong to a tournament. Every organizer shares them on the Teams and
players page (and organizers can also create teams, add players, and fill missing SteamIDs
inline inside a tournament's Teams and Players tabs), and a team can take part in several
tournaments at once. A tournament's lineup is the active members of its teams; inactive
members stay in the roster without playing. A player can be an active member of only one of
a tournament's teams, so a roster change or a joining team that would make someone play for
two of them is refused, with the player's name. Roster changes reach the lineups of open
tournaments. An archived tournament keeps the lineup it was played with, and reopening it
takes the current rosters again, unless they break that rule.

To protect live events and frozen archived history, players and teams referenced by any open
or archived tournament cannot be deleted (remove them from open tournaments first; archived
participants stay intact). Editing a player or team that plays in open tournaments (including
renaming, changing rosters, updating logos, or changing a SteamID) requires being an organizer
of every open tournament they take part in.

Match times avoid the other tournaments: a match starts once its teams and the players of their
lineups are free from the matches of other open tournaments. A tournament's times are planned
again when its matches change, its stages are activated, its knockout results come in, a roster
of its teams changes or it is reopened. Matches that still clash, for example because two
tournaments were planned at the same moment, are listed in the organizer view of the Schedule,
where Recalculate times plans the tournament again.

Team logos are public, since a team appears on the Details pages of every tournament it plays in.

### Organizer edits

Recorded results stay with the teams that played them. Before replacing a team
in a stage slot, clear that team's affected results, games and server configs in
Rounds. Clearing a knockout result also clears what the matches whose competitors
change had: their results, games, server configs and statistics. Other teams'
results are kept.

Every match counts the changes to its result (`revision`). Result commands send
the revision they were made from; when someone else changed the match meanwhile,
the API answers 409 (`stale_revision`) and the page shows the match as it is now.
A change that takes back more than its own result (games that stop counting,
a later knockout match's result or teams, a config or statistics, or a team that
already moved on to a later stage) is answered with 409
(`impact_not_acknowledged`) and a list of exactly those consequences. The page
shows them, and sends the change again with their `digest` once the organizer
agrees; if anything changed in between, the API asks again. A later stage keeps
the teams it took: going back a stage and activating it again moves them.
Every change is kept in the match's correction history (`match_result_changes`),
with who made it and an optional reason, and can be inspected from the match's
Timing and History controls in the organizer UI.

Regenerating Swiss pairings replaces the draft in one operation. Its name and
round stay the same, and a failure keeps the original pairings. Organizers can
also swap two teams across matches inside a draft Swiss round in two clicks
(`POST /api/tournaments/{id}/rounds/{round_id}/swap`) without deleting pairings.
Return a published round to draft before regenerating or swapping it, and clear
any draft results first.

Stage slots support one-click seeding (`Auto-fill in order` and `Shuffle teams`),
and when MatchZy is enabled on a tournament, new stages default to per-game scoring.

Team totals count published, played matches across the tournament. They follow
corrections, cleared scores and removed rounds; unpublished draft results do not
count. Stage standings continue to use each stage item's own ranking rules.

Teams with the same points are ranked by their matches against each other, then
by score difference, the difference of their games' scores (such as rounds),
total score and wins. Teams that are level on all of these keep the order of
their slots. The stage editor shows where that order alone decides who moves on,
before the next stage is activated.

### Series and games

A stage item says how many games its matches have (best of 1 to 9; a knockout
series has an odd number) and how organizers score them:

- **A score per match** (the default, and what older stage items keep): the score
  is entered as it is counted, such as 16-12.
- **A score per game**: organizers confirm each game's final score, in order,
  optionally with its map. The series result is the games won: a BO1 won 13-7 is
  1-0 in the bracket and 13-7 on its map. A drawn game counts for neither team
  but uses up a game, and a team that leads by more games than are left has won,
  as in MatchZy. Until then the match has no result. A knockout game needs a
  winner. A walkover is awarded in games won, and takes back the games played.

A match can have a custom duration and break margin of its own (editable in the
match's Timing control). It keeps the length it is played with once a config is
issued, a game confirmed or a result recorded; later changes of its stage item's
length only reach the matches that haven't started.

Planning counts in minutes per game: the stage's match duration, or else the
tournament's, times the series length, plus the break once. With 45-minute games
and a 10-minute break, a best of three takes 145 minutes, also when it is decided
early. A match's custom duration is its whole duration.

### MatchZy

[MatchZy](https://github.com/shobhit-pathak/MatchZy) runs Counter-Strike 2
matches on the game servers: the veto, ready-up, pauses and restores. Bracket
issues the configs those servers load and takes the statistics files they write.
Turning MatchZy on in a tournament's Settings needs `MATCHZY_KEY_SECRET` on the
server, players' SteamIDs (editable on Teams and players, in a tournament's Players
tab, or inline inside a match's Game server warning), and a stage item scored per
game. Settings includes one-click CS2 Active Duty map-pool presets, and game score
forms suggest maps from the configured pool. A player's SteamID shows only to the
organizers of the tournaments the player plays in; other organizers see that one
is saved, and only organizers of the player's open tournaments can change it.

- **Configs.** A match's Game server panel shows what its config would list: the
  teams in the order of the match's slots, the players of their lineups that have
  a SteamID, the map pool and the options. Prepare match issues it under a new
  run id, which MatchZy uses as its match id; rounds also provide a batch
  **Game servers** panel to prepare every ready match in a round and copy all
  console load commands at once. A config never changes: a changed lineup or
  setting needs a replacement, which is possible until a game is confirmed, and
  gets a new run id, so that MatchZy never reopens an old match.
  The panel copies the console command
  (`matchzy_loadmatch_url "<url>" "X-Bracket-Key" "<token>"`) or downloads the
  JSON for `matchzy_loadmatch` from a file under `csgo/`. A server can load the
  config until a game is confirmed or the result recorded. Use separate stats
  databases for staging and production servers, as run ids of two installations
  overlap.
- **Credentials.** Each config's command carries a token that reads only that
  config; the tournament's upload key (Settings) only sends statistics files.
  Neither changes results. Both are derived from `MATCHZY_KEY_SECRET` and a random
  value that turning MatchZy on and Replace every key renew: every earlier token
  and key stops working, also after turning MatchZy off and on again. Copy the
  load commands again after replacing keys. Every refusal answers servers with the
  same 403.
- **Statistics files.** MatchZy writes
  `csgo/MatchZy_Stats/<matchid>/match_data_map<mapnumber>_<matchid>.csv` after
  every map (map numbers count from 0). A server or script posts it as the
  multipart field `file` to `POST /api/tournaments/{id}/matchzy/stats` with the
  upload key in `X-Bracket-Key`; organizers can send it with the game's score.
  Files are at most 256 KiB: a larger file is refused, and a request too large to
  hold one gets 413 while it is still arriving. A file becomes the statistics of
  its game when it arrives; until the game's score is confirmed, its series shows
  Awaiting score. Servers send files for games whose score isn't confirmed yet:
  for a confirmed game they get 409 (`game_confirmed`), and organizers add the
  file with the game's score. So nothing a server sends is shown before an
  organizer has confirmed its game, and taking a game back hides its statistics
  until its score is confirmed again. The same file again changes nothing; another file
  for a game that has statistics is refused, until an organizer replaces them with
  the game's score. A game that stops counting loses its statistics, and so do
  the games of a config that is replaced or retired; a correction lists them
  first. Rows are attributed by the players the config listed, never by names or
  today's rosters.
- **Fallbacks.** Without the HTTP load, load the downloaded JSON. Without
  statistics, confirm the scores and send the files later with them. To pause
  uploads, turn MatchZy off: scores can still be entered, and the statistics
  received stay.

### Public pages

`GET /api/tournaments/{id}/details` returns everything the Details pages show in
one response, stored in the shared Redis cache (5 seconds TTL) across all backend
workers and invalidated immediately after any score, roster, team, player, or
tournament mutation commits. A venue full of phones that refresh every half
minute shares one Details load per tournament across all workers. Cached public
reads (`details`, `scoreboard`, `player_stats`) allow 600 requests a minute per
client address for visitors; organizers have no limit.

The other public reads of a tournament (tournament list, single tournament,
stages, players, teams, rankings, and standings) are computed on each request.
A client that can't manage the tournament gets 60 of those a minute per address;
its organizers have no limit.

Players' statistics, a match's scoreboard
(`GET /api/tournaments/{id}/matches/{match_id}/scoreboard`) and the tournament's
totals (`GET /api/tournaments/{id}/player_stats`), are shared in Redis across all
workers for up to 30 seconds and invalidated immediately when scores, statistics,
round publication, or team/player names change. They show the statistics of
confirmed games in published rounds only, and no SteamIDs. Average damage is over
every round of a map, also for a player who joined during it.

Unattended venue displays (`/present/schedule`, `/present/standings`, and
`/present/bracket`) show a pinned header with the tournament logo, live clock,
freshness indicator, scannable public QR code, and an optional auto-cycle mode
(`?cycle=1`) that rotates across Schedule, Standings, and Bracket.
