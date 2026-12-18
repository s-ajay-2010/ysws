# YSWS backend

A universal **You Ship, We Ship** backend. Teens build projects, log time in
Hackatime, ship a repo, reviewers approve it (in Ari), and approved hours pay a
program currency that is spent in a shop.

One deployment runs one YSWS. Organizers set it up in a web console, not in
code: name, currency, ship rules, sign-in, Hackatime, reviews, shop and where
their own frontend lives. Then they build whatever frontend they like on the
API. The same settings can also come from environment variables. Forked from
Javaland.

Django 5.2 + DRF + PostgreSQL 16, server-side sessions, no JWT, no paid APIs.

## For organizers: a backend in minutes

1. Deploy with the bare minimum: `SECRET_KEY`, `DATABASE_URL`,
   `FIELD_ENCRYPTION_KEYS`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`.
2. Run `python manage.py setup_code` on the server (or set `SETUP_CODE`), open
   `/app/setup` and enter the code.
3. Fill in the sections. Each save is live at once, with no redeploy:

   | Section | What you enter |
   | --- | --- |
   | Program | Name, short id, tagline, Ari track, contact, Slack channel |
   | Currency & payouts | Currency name and symbol, rate per approved hour, hour cap |
   | Ship rules | Required / capped languages, source files, minimum hours (with presets) |
   | Sign-in | Hack Club Auth client id and secret (the callback URL is shown to copy), sign-ups on/off, whether only verified accounts can ship |
   | Hackatime | Hackatime OAuth client id and secret |
   | Reviews | Your own reviewers, or Ari (program id, secrets, webhook URL to copy) |
   | Shop | Items with pictures, prices and stock; open or close the shop |
   | Integrations | Slack signing secret, Airtable sync |
   | Your frontend | Public URL, where to land after sign-in, allowed frontend origins |

4. Under **Sign-in**, sign in from the same browser: the first account through
   becomes the admin and the setup code stops working. From then on only
   admins open setup (also linked from the account menu).
5. Build your frontend. **Your frontend** has the endpoint list, copy-paste
   snippets (fetch client with CSRF, sign-in redirect, shipping a project,
   same-origin proxies), the OpenAPI schema, the live API reference and a
   `.env` export of the whole setup. Or fork `frontend/` (the participant
   app) and restyle it.

How it works: `apps/program` keeps one `ProgramConfig` row. Values the
organizers entered override the env; anything they didn't falls back to it.
Credentials are encrypted at rest and never sent back to the browser. Every
save is checked as a whole (e.g. a required-language share needs a required
language), and frontend origins entered there get CORS, CSRF and post-sign-in
redirects.

## Making it your YSWS with env vars

Everything below can be set in the setup console instead; a value saved there
wins over the env. Set these in `.env` (all optional; see `.env.example` for
every variable):

| Variable | Default | What it does |
| --- | --- | --- |
| `PROGRAM_NAME` | `YSWS` | Shown on every page, in the API docs and sent to Ari |
| `PROGRAM_SLUG` | from the name | Machine name, sent to Ari as `meta.program_slug` |
| `PROGRAM_TAGLINE` | `You Ship, We Ship.` | Landing page line |
| `PROGRAM_TRACK` | `software` | Ari track for every ship |
| `PROGRAM_SLACK_CHANNEL`, `PROGRAM_CONTACT_EMAIL` | blank | FAQ "where can I ask" answer |
| `CURRENCY_NAME`, `CURRENCY_SYMBOL` | `Tokens`, `TK` | What the currency is called |
| `CURRENCY_PER_HOUR` | `5` | Paid per approved hour |
| `MAX_HOURS_PER_PROJECT` | none | Cap on paid hours per project |
| `REQUIRE_VERIFICATION` | `false` | Only accounts Hack Club Auth reports as verified may ship |

### Project rules

`apps/projects/checks.py` decides whether a project may ship. With no rules set,
every project is eligible. The built-in rules:

| Variable | Rule |
| --- | --- |
| `LANG_REQUIRED` + `LANG_MIN_RATIO` | These languages together must be at least this share of the code |
| `LANG_CAPPED` + `LANG_CAPPED_MAX_RATIO` | These languages may be at most this share |
| `SOURCE_EXTENSIONS` + `MIN_SOURCE_FILES` | At least N files with these extensions in the repo |
| `MIN_SHIP_HOURS` | At least this much Hackatime time on the linked projects |
| `IGNORE_LANGS` | Languages left out of every ratio |

Language shares come from GitHub's byte counts, or Hackatime's seconds when
GitHub has nothing. A failed rule holds the project at `needs_checkpoint` with
the reasons shown to the maker; no language data while a language rule is set
sends it to a reviewer instead.

Presets:

```bash
# Java only (what Javaland ran)
LANG_REQUIRED=Java LANG_MIN_RATIO=0.9 LANG_CAPPED=Kotlin,Scala,Groovy,Clojure
LANG_CAPPED_MAX_RATIO=0.02 SOURCE_EXTENSIONS=.java MIN_SOURCE_FILES=3

# Rust
LANG_REQUIRED=Rust LANG_MIN_RATIO=0.8 SOURCE_EXTENSIONS=.rs MIN_SOURCE_FILES=2

# Web games, at least 10 hours each
LANG_REQUIRED=JavaScript,TypeScript,HTML,CSS LANG_MIN_RATIO=0.7 MIN_SHIP_HOURS=10
```

Rules that can't be written as settings go in code: `PROJECT_CHECKS` takes
comma-separated dotted paths to callables that get a `CheckInput` (languages,
file paths, total seconds and the project) and return a list of reasons the
project fails:

```python
# myprogram/checks.py   ->   PROJECT_CHECKS=myprogram.checks.needs_readme
def needs_readme(data):
    names = {path.lower() for path in data.file_paths or ()}
    return [] if "readme.md" in names else ["add a README.md"]
```

## Status

| Phase | Scope | State |
| --- | --- | --- |
| 1 | Scaffolding, settings, env flags, CI | done |
| 2 | accounts, OAuth, sessions, roles, permissions, rate limits, audit | done |
| 3 | Hackatime client, projects, GitHub client, project check engine | done |
| 4 | Ship flow, `needs_checkpoint`, reviews (Ari-backed) | done |
| 5 | Currency ledger, shop, orders, fulfillment | done |
| 7 | Integrations (Airtable, Slack), cron, admin tools, impersonation | done |
| 8 | OpenAPI, seed script, runbook | done |
| 9 | User-facing site shell (landing, dashboard, sign-out) | done |
| 10 | Program-agnostic: configurable identity, currency and project rules | done |

## React app

`frontend/` is a React + TypeScript app (Vite, Tailwind, TanStack Query) that
does everything a participant needs: landing page, a dashboard with a setup
checklist, a three-step ship flow (details, checks, ship) with Hackatime
project picking and cover upload, the shop, orders, a wallet with the ledger
history, and settings. It reads the program's name, currency and rules from the
API, so it needs no per-program changes. Admins keep using the Django panel at
`/admin`.

```bash
make frontend-install
make run            # Django on :8000
make frontend-dev   # Vite on :5173, proxies /api and /media to Django
```

Open http://localhost:5173/app/. For sign-in to come back to Vite in dev, point
the OAuth redirects through it: `HACKCLUB_REDIRECT_URI` and
`HACKATIME_REDIRECT_URI` at `http://localhost:5173/api/v1/...`.

In production, `make frontend-build` writes `frontend/dist/`; Django then serves
the assets from `/static/app/` (run `collectstatic` after building) and the page
for every `/app/...` route. Set `AUTH_POST_LOGIN_REDIRECT=/app/dashboard` to land
people in the app after sign-in. Same origin, so sessions, CSRF and the CSP work
unchanged.

The app uses two endpoints made for it:

* `GET /api/v1/session` (public) - program, rules, shop state, the signed-in
  user (or `null`) with balance and Hackatime state, pending flash messages,
  and a CSRF token (the CSRF cookie is HttpOnly).
* `GET /api/v1/hackatime/projects` and `PUT /api/v1/projects/{id}/hackatime/`
  `{"names": [...]}` - list and link Hackatime projects (names must be the
  owner's own).

## Local development

Requires Python 3.12 and PostgreSQL 16.

```bash
make install
cp .env.example .env          # fill SECRET_KEY and the OAuth client values
createdb ysws                 # or use DATABASE_URL=sqlite:///db.sqlite3
make migrate                  # migrate + cache table + waffle flags
make run                      # http://localhost:8000
```

Tests need no database server by default (in-memory SQLite); pass
`TEST_DATABASE_URL=postgresql://...` to run them against PostgreSQL:

```bash
make test
make lint
```

## Deployment

Production runs on Vercel, which serves `config.wsgi:application` (see
`[tool.vercel]` in `pyproject.toml`) and installs the dependencies listed in
`pyproject.toml`. Run `migrate`, `createcachetable` and `sync_flags` as a
separate step - **never** on app boot.

## Configuration

Everything is read from the environment once, at boot, through `config/env.py`.
Missing or invalid values are reported **together** in a single
`ImproperlyConfigured`, and `config/settings/prod.py` refuses to start with
`DEBUG=true`, a placeholder `SECRET_KEY`, wildcard/loopback hosts, plain-http
CSRF origins while HSTS is on, or a per-process cache backend.
See `.env.example` for the full list.

Two layers of flags:

* **Static, boot time** (`config/flags.py`, `settings.ENV_FLAGS`): ratios, prices,
  maintenance mode, integration switches. Changing one requires a restart.
* **Runtime, waffle** (`apps/common/flags.py`): `shop_open`. Toggleable in the
  admin; `manage.py sync_flags` creates missing rows with registry defaults.

## Accounts and sign-in

Sign-in is Hack Club Auth only: there is no local password anywhere. Identity is
the OIDC `sub` claim (`User.hca_id`, the username field), so a person keeps the
same account even if their email or name changes at HCA. The admin neither shows
nor sets passwords (the auth admin's set-password view is not routed), and
`apps.accounts.backends.HackClubAuthBackend` refuses every credential check, so
even a password written by a management command or by hand cannot sign anyone
in - only the OIDC callback opens a session. The password validators refuse every
password too (`apps/accounts/passwords.py`), so `manage.py changepassword` and
`createsuperuser`'s prompt abort with that reason instead of storing a hash that
cannot open a session.

* `GET /api/v1/auth/login` mints a single-use `state`, OIDC `nonce` and PKCE
  verifier, stores them in the server-side session and redirects to HCA.
* `GET /api/v1/auth/callback` compares `state` with `compare_digest`, exchanges
  the code over a timed `httpx` call, verifies the ID token signature against
  HCA's JWKS and then checks `iss`, `aud`/`azp`, `nonce`, `exp`/`iat` and `sub`.
  With `ALLOW_SIGNUPS=false` unknown subjects are refused; existing accounts
  can still sign in.
* `POST /api/v1/auth/logout` (CSRF protected) flushes the session and is audited.
* `GET/PATCH /api/v1/me`, `GET /api/v1/users` (reviewers), `GET/PATCH
  /api/v1/users/{id}`, `POST /api/v1/users/{id}/role|ban|unban` (admins).

Roles are `user` and `admin`; reviewing is a separate per-user flag
(`is_reviewer`), and admins can always review. Reads are scoped so another user's
account is a 404; writes resolve the row and return an explicit 403. Only
`display_name` is user-writable - every privileged field is rejected with 400.
Bans delete the stored sessions, and a banned session is logged out on its next
request.

Rate limits use the shared cache (database cache, or Redis with `REDIS_URL`), keyed
by user id and otherwise by a hashed client IP, and return 429 with `Retry-After`.
Login, callback, `/me` writes and the user list are limited; see
`settings.RATE_LIMITS`.

Every sign-in, sign-out, role change and ban writes one row to `apps/audit`
(`AuditEvent`), attributed to the actor, request id, IP and user agent. The log is
append-only at the model, queryset and (on PostgreSQL) trigger level - metadata
that looks like a credential is refused outright.

## Currency ledger and shop

The ledger is the only record of money. `amount` is signed - an approved ship or a
refund is positive, a purchase is negative - so a balance is always
`SUM(amount)` and cannot drift from the history. Rows are append-only at the model
and queryset level, and each one carries an idempotency key so a retried
request cannot move currency twice.

* `GET /api/v1/ledger/` - your own rows (`admin` sees everyone's).
* `GET /api/v1/ledger/balance` - `{"balance": 40}`.
* `GET /api/v1/shop/items/` - active items and stock.
* `POST /api/v1/shop/orders/` - `{"item_id": 1, "quantity": 2}`. Optional
  `Idempotency-Key` header: a replay returns the first order and charges once.
* `POST /api/v1/shop/orders/{id}/cancel/` - admin only, pending only; restocks and
  refunds through the ledger.
* `POST /api/v1/shop/orders/{id}/fulfill/` and `/refund/` - admin only; a
  refund restocks and credits the order total back.

The shop needs both `ENABLE_SHOP` (boot time) and the `shop_open` waffle flag
(runtime, off by default). Placing and cancelling an order lock the buyer's row
before reading the balance and lock the item before touching stock, so
concurrent orders cannot overspend or oversell; stock and price are edited in
the admin panel, and orders are read-only in the Django admin.

The admin panel lives at `/admin` (`/admin/` redirects there; old `/panel/`
links redirect too). Django's own admin is at `/django-admin/`.

## Health

`GET /api/v1/health` checks the database and the shared cache and returns 503
when either is down. `GET /healthz` is a plain-text liveness probe.

## User-facing site

The server-rendered site lives in `apps/web`; page templates are in
`templates/web/` and its stylesheet is `apps/web/static/web/site.css`.

* `GET /` - public landing page; signed-in users have their projects at `/home`.
* `GET /rsvp` - the RSVP page (`/landing/` redirects here).
  Set `RSVP_ONLY=true` to run a deployment that serves only this page (and
  `/healthz`; `/` redirects to `/rsvp`): it boots with no other variables, no
  database and no Hack Club or encryption keys, and every other path is a 404.
* `GET /dashboard/` - signed-in overview of balance, projects and orders.
* `POST /logout/` - sign out and return to the landing page.

Sign-in reuses `/api/v1/auth/login`; `AUTH_POST_LOGIN_REDIRECT` defaults to
`/dashboard/`. To add a page, put the view in `apps/web/views.py`, the template
under `templates/web/`, and the path in `apps/web/urls.py`.

## Layout

```
config/            settings (base/dev/test/prod), env parsing, flags, logging, urls
templates/         server-rendered page templates
apps/common/       health, middleware, pagination, waffle flag registry
apps/web/          landing page, dashboard, site CSS
apps/accounts/     users, roles, sessions, OAuth, impersonation
apps/audit/        append-only audit log (sign-ins, roles, bans, flag flips)
apps/hackatime/    encrypted tokens, language stats
apps/projects/     projects, ship flow, configurable project checks
apps/reviews/      ship submissions, Ari webhook, decisions
apps/ledger/       append-only currency ledger
apps/shop/         items, orders, fulfillment
apps/integrations/ GitHub, Airtable, Slack, webhooks
apps/program/      organizer setup console API, live config over env
tests/             permission matrix, concurrency, webhook, project-check unit tests
```

## AI usage

AI wrote ts I watched it write, then I reviewed every line and checked everything for vulnerablity.

## Quality gates (CI)

`ruff check`, `ruff format --check`, `bandit`, `pip-audit`, Django system checks,
missing-migration check and `pytest` against postgres:16.
