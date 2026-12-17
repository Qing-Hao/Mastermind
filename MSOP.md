# MSOP copy of Mastermind

This folder is a plain copy of QH's Mastermind (see `QH_SOURCE.md`, decision 013).
Our changes are small hooks into QH's files, plus our own `app/msop_*.py` files.

## QH features hidden in our copy (decision 008, option A: hide, don't delete)

The code stays. Only the way in is closed.

- Map tab (`tab-map` is `hidden` in `app/static/index.html`)
- Sprint tab (`tab-sprint` is `hidden`)
- Issues tab (QH's `app.js` no longer boots at all: `msop_core.js` sets `window.MSOP_OWN_SHELL`)
- Story points, weeks per phase, velocity rule V1, ideas, Promote and the six-step
  status ladder: hidden as the build plan reaches them.
- The routes of every hidden feature answer 404 through our middleware
  (`MSOP_HIDDEN_PREFIXES` in `app/main.py`): sprints, template, graph, tracks,
  issues, quarter goals, fortnight, workload, mine, `/auth/*`, `/api/sso`.
- QH's change history and reads our screens never use answer 404 as well (decision 021,
  T-077 N10): `/api/versions`, `/api/blame`, `/api/people`, `/api/portfolio`, `/api/rules`,
  `/api/late`, `/api/search`, and GET of `/api/projects`, `/api/projects/{id}` (and its
  `shift` and `milestones`), `/api/deliverables`, `/api/milestones`.
- **Import** (`POST /api/import`, and its More > Import button) is hidden too
  (decision 014 Q3): QH's import clears only QH's tables, so our rows would be
  left pointing at old project ids. Export stays, for managers only.
- QH's project edit (`PUT /api/projects/{id}`) and phase add, edit, layout and shift routes
  answer 404 too (decision 016, `MSOP_HIDDEN_PATTERNS` in `app/main.py`): the project page
  uses `/api/msop/projects/{id}` and `/api/msop/phases/{id}`. Still open, because the page
  uses them: milestone and task routes, `DELETE /api/phases/{id}`, `DELETE /api/projects/{id}`.
- A `#map`, `#sprint` or `#issues` link, or a remembered view of those, is
  ignored (`HIDDEN_VIEWS` in `app.js`).

Renamed tabs: Project is now "Project Status", Portfolio is now "Gantt Chart".

## Our files

- `app/msop_schema.py`: our tables and columns (Task 1)
- `app/msop_auth.py`: password hashing and session payloads (pure)
- `app/msop_store.py`: people in SQLite (never returns `password_hash`)
- `app/msop_routes.py`: sign-in, `/api/msop/me`, `/api/msop/people`, and the
  write guard run by the middleware
- `app/msop_permissions.py`: who may do what (decision 011). A write to an `/api`
  route that is not listed there needs a manager, so a new route fails closed.
  Project delete is managers only (decision 014 Q1). `/api/msop/*` routes are not
  covered by it and must check for themselves.
- `app/msop_admin.py`: admin command (below)
- `app/static/msop_signin.html`: the sign-in page at `/msop/signin`
- `app/static/msop_core.js`, `msop_shell.js`, `msop_overview.js`, `msop_project.js`,
  `msop_gantt.js`, `msop_expectations.js`, `msop_performance.js`, `msop_people.js`,
  `msop_settings.js` (Settings and its tabs; People is the first), `msop_live.js` (live editing), `msop.css`:
  our screens. `msop_core.js` sets `window.MSOP_OWN_SHELL`, which makes QH's `app.js` skip
  its boot (it would call hidden routes); QH's `.app` stays in the page but is not shown.
  No `innerHTML` in these files. They call our `/api/msop/...` routes, plus the QH routes
  the project page still uses (milestones, tasks, phase delete, project delete,
  dependencies); see `tests/test_msop_screens.py`.
- Hooks in `app/main.py`: the router include, the `require_msop_session`
  middleware, and the 404s for hidden QH routes
- Tests: `tests/test_msop_*.py`, helpers in `tests/msop_helpers.py`

## Live editing (decision 023)

Pages refresh without a reload over QH's `/ws`. The socket is accepted only with our session
cookie and a same-origin `Origin` (T-080), and a message carries no data: the page asks for what
it shows with its normal calls. **Go-live note (spec question 5):** the proxy chosen at go-live
must pass WebSocket upgrades on `/ws` (and forward the host, as decision 022 describes), and the
app must run with one worker, because the socket registry lives in process memory. Without it
the page works but shows "Live updates paused. Reconnecting." and changes appear on reload.

## Account logos (decision 029)

Logos live in the `account_logo` table (PNG, JPEG or WebP, 200 KB at most, one per account,
sent as base64 in a JSON body, so no upload package). They are **not** in QH's `/api/export`
and import, and they **are** in the startup database backups, because they are in the database
file. A logo is served by `GET /api/msop/accounts/{id}/logo` to anyone signed in.

## Sign-in

Every page and `/api/*` route needs our session (8 hours). Wrong passwords are slowed, not
locked for good: five failures for one handle from one client, or twenty from one client,
lock sign-in for a minute (in memory, one worker; T-077 N3).
People are created by the admin. First person, from `mastermind/`. The command prompts for
the password (10+ characters, typed twice), so it stays out of the shell history:

    .venv\Scripts\python.exe -m app.msop_admin create --handle admin1 --name "Avery Admin" --admin --manager
    .venv\Scripts\python.exe -m app.msop_admin reset --handle admin1

`--db PATH` picks another database file. `--password` still exists for scripts and tests.

**Same-host protections (decision 021).** Every response says `X-Frame-Options: DENY` and
`frame-ancestors 'none'`. `/api/msop/*` answers carry `Cache-Control: no-store`, so the
Performance JSON and CSV are not kept by a shared PC. A state-changing `/api/` request
whose `Origin` is another host (or another port), or whose `Sec-Fetch-Site` is not
same-origin, is refused with 403. Clients that send neither (curl, tests) still need the
session cookie.

**Concurrent edits (T-077 I2).** The project page sends what it loaded (`base`) with each
save of the Objective, Details, stakeholders and people. If someone else changed that field
since, the answer is 409 and the page refreshes. Project and phase changes record who made them.

**Test-only switch `MSOP_AUTH=off`.** QH's own tests call routes without a
session, so `conftest.py` sets `MSOP_AUTH=off` for every test file that is not
`test_msop_*.py`. The middleware honours it only when `PYTEST_CURRENT_TEST` is
also set. Never put it in `.env`.

**Sessions.** The cookie carries the person's `session_version`. Sign-out, a
password change, an admin reset and disable/enable each bump it, so a copied
cookie stops working at once (signing out ends every browser of that person;
changing your own password keeps the browser you did it in). `/ws` is checked
too: it is accepted and then closed 1008, so the page goes to sign in.

**Sessions across restarts.** With `/auth/settings` hidden, `MASTERMIND_SESSION_KEY`
in `.env` is the only way to keep sessions across a restart. Without it,
`auth.py` makes a per-process key and everyone is signed out on each restart.

**Behind a TLS proxy** (team access, DM-6): the cookie's Secure flag is set from
`request.url.scheme`, which reads http behind a proxy. Run uvicorn with `--proxy-headers
--forwarded-allow-ips <the proxy's address>` then, so the Secure flag is set. The
sign-in throttle counts clients by that address too.

Writes and `/ws` are accepted only from our own pages: the browser's `Origin` must match
the `Host` the app sees. Many proxies rewrite `Host`, so the proxy must also send
`X-Forwarded-Host` (the public name), and uvicorn must be started with
`--proxy-headers --forwarded-allow-ips <the proxy's address>`. The app believes
`X-Forwarded-Host` only when `--forwarded-allow-ips` (or `FORWARDED_ALLOW_IPS`) is set,
and never when `--no-proxy-headers` is given.

- **nginx:** `proxy_set_header Host $host;` and `proxy_set_header X-Forwarded-Host $host;`
  plus `X-Forwarded-For`, `X-Forwarded-Proto`, and for `/ws` the `Upgrade` and
  `Connection` headers with `proxy_http_version 1.1;`.
- **IIS (Application Request Routing):** turn on "Preserve host header" in the ARR
  proxy settings, or add the server variable `HTTP_X_FORWARDED_HOST` set to
  `{HTTP_HOST}` in the URL Rewrite rule (allow it under "View Server Variables").

The proxy to use at go-live is still open (decision 022).

**Request size (open, T-108 N3):** the app reads a whole JSON body before it checks it (a logo
upload is checked for length after parsing), and nothing in it caps the size. At go-live the proxy
should cap request bodies on `/api/`, for example 1 MB (nginx: `client_max_body_size 1m;`).

## Edits to QH's files beyond the plan's hooks

- `app/db.py`: `list_people` and `upsert_person` name their columns so
  `password_hash` can never come back. Keep these if QH's `db.py` is merged later.

## Seed data (fake)

`scripts/msop_seed.py` fills an empty database with invented people and clients,
through the store functions. It needs `--db` every time (it ignores `MSOP_DB_PATH` and `.env`) and refuses a database that already has a person or a project.
Dates are offsets from the day it runs.

    .venv\Scripts\python.exe scripts\msop_seed.py --db C:/dev/msop-data/dev.db

Keep the dev database outside OneDrive and the repo (decision 007).

| Handle | Name | Password | Notes |
|---|---|---|---|
| `kx` | Kira Xander | `fakepass-kx12345` | manager and admin |
| `aisha` | Aisha | `fakepass-aisha1` | Lead of Loan Portal Revamp; also on Checkout Redesign |
| `ben` | Ben | `fakepass-ben12345` | Lead of Checkout Redesign, Quote Calculator, Partner Portal |
| `chong` | Chong | `fakepass-chong1` | Lead of Inventory Sync, Returns Portal |
| `devi` | Devi | `fakepass-devi123` | Lead of Mobile Banking Pilot, Vendor Onboarding, Legacy Data Migration |
| `eli` | Eli (left the team) | `fakepass-eli1234` | disabled; on Legacy Data Migration |

Nine projects across Northwind Bank, Contoso Retail and Fabrikam Logistics, covering
all five statuses, a deadline moved twice, a late milestone, a project quiet for 21
days, met / not met / not assessed expectations, a cancelled project, an early and
a late completion, and last year's project with an expectation judged this year.

## Running

`mastermind/.env` holds `MASTERMIND_SSO=off` (gitignored). From `mastermind/`:

    .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 4002

Run with one worker (the sign-in throttle and live updates live in process memory).

`MSOP_DB_PATH` is required (decision 021). Set it in `.env` or the environment to the full
path of the database file, outside OneDrive. **The server refuses to start without it**, so
the database can never fall back to `data/` inside the repo folder. (PowerShell:)

    $env:MSOP_DB_PATH = "C:/dev/msop-data/dev.db"

`scripts/msop_seed.py` and `python -m app.msop_admin` read `.env` the same way the server
does, and use the path when `--db` is not given.
