# YSWS backend (TypeScript)

A Hack Club "You Ship, We Ship" program backend in TypeScript: the same
`/api/v1` contract and `ysws.json` as the Django backend, so the builder's
starter site (and any frontend written for the Django backend) works
unchanged.

**Stack:** Node 22.12+, [Hono](https://hono.dev), [Drizzle](https://orm.drizzle.team)
on PostgreSQL, [zod](https://zod.dev), [jose](https://github.com/panva/jose).
Tests use [vitest](https://vitest.dev) with an in-process Postgres
([PGlite](https://pglite.dev)). Versions are pinned and `package-lock.json` is
committed.

## Run it locally

```bash
cp .env.example .env          # then fill in DATABASE_URL, FIELD_ENCRYPTION_KEYS, ...
npm ci
npm run build
npm run cli -- gen-key        # paste the output into FIELD_ENCRYPTION_KEYS
set -a; . ./.env; set +a      # or use your own env loader
npm run migrate               # apply drizzle/*.sql (idempotent)
npm start                     # http://localhost:8000
```

For development, `npm run dev` restarts on change (`npm run migrate:dev`
migrates from source). `npm test` runs the suite (no database needed), and
`npm run typecheck` checks types.

The first admin: sign in once, then `npm run cli -- make-admin you@example.com`
(an email, Slack ID or Hack Club Auth subject). The change is audited. After
that, admins manage roles through `POST /api/v1/users/:id/role`.

## How it is configured

* **`ysws.json`** (next to `package.json`, or the path in `YSWS_SPEC`): the
  program's blueprint, same schema and defaults as the Django backend's
  `config/spec.py`. Validated at boot; a bad file stops the process with every
  problem listed. Its `env` block gives defaults for environment variables.
* **Environment variables:** see [`.env.example`](.env.example). The names
  match the Django backend's, so one `.env` serves either (the `DJANGO_`
  host and origin variables are read too). A real variable always wins over
  `ysws.json`. Required: `DATABASE_URL`, `FIELD_ENCRYPTION_KEYS`, and in
  production `ALLOWED_HOSTS`.
* **`site/`** (or `SITE_DIR`): the starter participant site the builder
  generates. When present it's served at `/app/`, with its files under
  `/static/site/`, and `/` redirects there.

`reviews.mode` must be `ari`: the built-in review pipeline (claims, review
stages, the reviewer panel) is in the Django backend only, and this backend
refuses to boot rather than leave ships unreviewed.

## API

All JSON, under `/api/v1`. Errors look like `{"detail": "...", "code": "..."}`;
validation errors like `{"field": ["message"]}`. Lists are cursor pages:
`{"next", "previous", "results"}`.

| Endpoint | Who | What |
| --- | --- | --- |
| `GET /session` | anyone | program, rules, `shop_open`, the signed-in `user` (or `null`), flash `messages`, `csrf_token` |
| `GET /auth/login?next=` | anyone | starts Hack Club Auth sign-in (OIDC + PKCE) |
| `GET /auth/callback` | anyone | finishes it; rotates the session |
| `POST /auth/logout` | anyone | signs out (204) |
| `GET /hackatime/connect?next=` · `GET /hackatime/callback` | user | links Hackatime (OAuth + PKCE) |
| `GET /hackatime/account` · `POST /hackatime/disconnect` · `POST /hackatime/sync` | user | the link |
| `GET /hackatime/projects` | user | your Hackatime projects since `HACKATIME_START_DATE` |
| `GET, POST /projects/` | user | your projects (admins: everyone's) |
| `GET, PATCH, PUT, DELETE /projects/:id/` | owner | one project; writes refused (409) once shipped |
| `PUT /projects/:id/hackatime/` | owner | `{"names": [...]}`: which Hackatime projects count |
| `POST /projects/:id/check/` | owner | run the project check |
| `POST /projects/:id/ship/` | owner | check, then submit to Ari |
| `GET /shop/items/` · `GET /shop/items/:id/` | anyone | the catalogue |
| `POST /shop/items/` · `PATCH /shop/items/:id/` | admin | manage the catalogue (audited) |
| `GET, POST /shop/orders/` · `GET /shop/orders/:id/` | user | your orders; `Idempotency-Key` header on POST |
| `POST /shop/orders/:id/{fulfill,cancel,refund}/` | admin | never on your own order |
| `GET /ledger/` · `GET /ledger/balance` | user | your ledger rows (admins: all; `?mine=1` for yours) |
| `GET, PATCH /me` | user | your account (`display_name` only is writable) |
| `GET /users` · `GET, PATCH /users/:id` | admin | accounts |
| `POST /users/:id/{role,reviewer,ban,unban,adjust}` | admin | audited account and balance changes |
| `POST /webhooks/ari` | Ari | HMAC-signed review decisions |
| `GET /health` · `GET /healthz` | anyone | liveness (the first also checks the database) |

Trailing slashes are optional everywhere.

## Security

Ported from the Django backend:

* **Sessions:** server-side, in Postgres. The `sessionid` cookie is random,
  HttpOnly and SameSite=Lax; the table keeps only its SHA-256. Signing in
  rotates it, and banning a user deletes their sessions.
* **CSRF:** every unsafe request must send `X-CSRFToken` matching the
  HttpOnly `csrftoken` cookie (scripts get the token from `GET /session`), and
  its `Origin` (or `Referer` over HTTPS) must be this site, a
  `CSRF_TRUSTED_ORIGINS` entry or a `CORS_ALLOWED_ORIGINS` entry. Only the Ari
  webhook is exempt; it is authenticated by its HMAC signature instead.
* **Sign-in:** state, nonce and PKCE verifier live server-side and are
  compared in constant time; the ID token's signature (RS256/PS256/ES256 from
  the provider's JWKS), issuer, audience, `azp`, nonce, expiry and subject are
  all checked. `next` redirects are same-site only.
* **Encrypted OAuth tokens:** Hackatime tokens are stored with Fernet
  (AES-128-CBC + HMAC-SHA256), compatible with Python's `cryptography`, so
  the Django backend's `FIELD_ENCRYPTION_KEYS` work. The first key encrypts,
  all keys decrypt, so keys can be rotated.
* **Audit log:** sign-ins and failures, account creation and changes, role,
  reviewer and ban changes, Hackatime links, ship submissions and decisions,
  orders, refunds, catalogue changes and balance adjustments each write an
  `audit_events` row in the same transaction as the change. Metadata keys that
  look like credentials are refused.
* **Money:** the balance is the sum of `ledger_entries`; both that table and
  `audit_events` are append-only (a Postgres trigger rejects UPDATE and
  DELETE). An order locks the buyer's row, then the item's, checks the
  balance and writes the charge in one transaction. A ship is credited at most
  once per project, whatever the webhook does.
* **Ari webhook:** HMAC-SHA256 over `timestamp.delivery_id.body`, a 5-minute
  window, a 256 KiB cap, one application per delivery id, and only for the
  submission id that is currently under review.
* **Rate limits** (per user, or per hashed IP, IPv6 by /64), counted in
  Postgres so every process shares them: sign-in 20/h, callback 60/h, sign-out
  60/h, Hackatime connect 20/h, ship 30/h, check 60/h, orders 30/h, and 600/h
  for everything else.
* **Hosts and headers:** `ALLOWED_HOSTS` is enforced; responses carry a CSP,
  `X-Frame-Options`, `nosniff` and, with secure cookies, HSTS.

## Deploy

**Docker** (any host that runs containers: Railway, Fly.io, Render, a VPS):

```bash
docker build -t ysws-backend .
docker run -p 8000:8000 --env-file .env ysws-backend
```

The container runs the migrations, then the server, on every start.

**Railway / Render without Docker:** build command `npm ci && npm run build`,
start command `npm run start:prod` (migrate, then serve). Add a Postgres
database and set its URL as `DATABASE_URL`. Behind their proxy, set
`TRUST_PROXY=true`.

Serverless platforms (Vercel functions) don't fit well: this is a long-running
Node server with a connection pool.

In production set `NODE_ENV=production`, `ALLOWED_HOSTS`, the public
`HACKCLUB_REDIRECT_URI` and `HACKATIME_REDIRECT_URI`, and point your Ari
program's webhook at `https://<host>/api/v1/webhooks/ari`.

## What the Django backend has that this one doesn't

* The own-review pipeline: review stages, claims, drafts, the reviewer panel,
  fraud flags, reviewer pay and the NDA check (`reviews.mode: "own"`).
* Server-rendered pages, the organizer setup console (`/app/setup`) and the
  Django admin; here admins use the API and the CLI.
* Slack, Airtable and RSVP-only mode; impersonation; project cover uploads and
  shop item image uploads (items take an image URL instead).
* Runtime flags (waffle), maintenance mode, the OpenAPI schema and docs.
* Payout events from `ysws.json` apply, but there is no table to add more at
  runtime.
