# YSWS backend (Ruby on Rails)

A ready-to-deploy backend for a Hack Club "You Ship, We Ship" program, written
in Rails 8 on PostgreSQL. It is the Rails alternative to the Django backend the
YSWS builder generates: it reads the same `ysws.json` and serves the same
`/api/v1` contract, so the builder's starter site (`site/`, served at `/app/`)
runs against it unchanged.

Participants sign in with Hack Club Auth, link Hackatime, create projects and
ship them to [Ari](https://ari.hackclub.com) for review. Ari's decision webhook
moves the project on and, on approval, credits the ledger once. Currency is
spent in the shop.

## Run it locally

You need Ruby 3.3+ and PostgreSQL 14+.

```bash
bundle install
cp .env.example .env    # dev works without it; fill in the Hack Club Auth/Hackatime/Ari values to sign in
set -a && . ./.env && set +a
export RAILS_ENV=development DATABASE_URL=postgresql://localhost/ysws_development
bin/rails db:prepare
bin/rails server        # http://localhost:3000/app/
```

In development the encryption key falls back to a fixed dev-only value, so you
only need `DATABASE_URL`. To sign in locally, register
`http://localhost:3000/api/v1/auth/callback` as a redirect URI on your Hack
Club Auth app.

Make yourself an admin after your first sign-in:

```bash
bin/rails "ysws:promote_admin[you@example.com]"
```

Check `ysws.json` without starting the server: `bin/rails ysws:check_spec`.

## Tests

```bash
createdb ysws_test      # or set TEST_DATABASE_URL
RAILS_ENV=test bin/rails db:schema:load
bin/rails test
```

The suite covers sign-in (state, nonce, signature, audience, PKCE, closed
sign-ups, bans, rate limits), CSRF, projects and shipping to Ari, the shop
(balance checks, idempotency keys, a real concurrency test against row locks,
admin refunds), the ledger (one credit per project, append-only rows, payout
blocks), the Ari webhook (HMAC, freshness, delivery dedupe, the live
submission id rule), Hackatime linking (encrypted token, one identity per
account) and admin role changes. Every outside service is stubbed with WebMock.

## Deploy

The `Dockerfile` builds a production image that runs `bin/rails db:prepare` and
then Puma on `$PORT` (3000 by default):

```bash
docker build -t ysws .
docker run --env-file .env -p 3000:3000 ysws
```

On any platform that runs containers (Fly, Render, Railway, Coolify, a VPS):

1. Create a PostgreSQL database and set `DATABASE_URL`.
2. Set `SECRET_KEY_BASE` (`bin/rails secret`) and `FIELD_ENCRYPTION_KEYS`
   (`bin/rails ysws:generate_key`). Production won't boot without them.
3. Set the Hack Club Auth, Hackatime and Ari values from `.env.example`, with
   redirect URIs on your real domain (`https://your.domain/api/v1/auth/callback`
   and `.../api/v1/hackatime/callback`).
4. In Ari, point the program's webhook at `https://your.domain/api/v1/webhooks/ari`.
5. The health check is `GET /healthz`.

Run one Puma process per container (threads are fine): rate limits and OIDC
discovery are cached in memory, per process.

## Configuration

* **`ysws.json`** (project root, or the path in `YSWS_SPEC`) holds the program's
  shape: reviews, multipliers, events, payout blocks, ship fields, modules and
  an `env` block of defaults. It's validated at boot and a bad file stops the
  process with every problem listed. The schema and defaults match
  `config/spec.py` in the Django backend; the parser is `lib/ysws/spec.rb`.
* **Environment variables** are listed in [`.env.example`](.env.example). A real
  environment variable always wins over `ysws.json`'s `env` block.

## API

All under `/api/v1`. JSON in and out; errors are `{"detail", "code"}` and
field errors `{"field": ["message"]}`. Lists are paginated as
`{"next", "previous", "results"}` (`?page_size=`, up to 100).

| Endpoint | |
| --- | --- |
| `GET session` | Program, rules, shop state, the signed-in user (or `null`), one-shot messages and the CSRF token |
| `GET auth/login?next=` · `GET auth/callback` · `POST auth/logout` | Hack Club Auth sign-in (OIDC code flow with PKCE and nonce) |
| `GET me` · `PATCH me` | Your account; only `display_name` is writable |
| `GET/POST projects` · `GET/PATCH/PUT/DELETE projects/:id` | Your projects (reviewers and admins read all) |
| `PUT projects/:id/hackatime` · `POST projects/:id/check` · `POST projects/:id/ship` | Link Hackatime projects, run the project check, ship to Ari |
| `GET hackatime/connect` · `GET hackatime/callback` · `GET hackatime/account` · `GET hackatime/projects` · `POST hackatime/disconnect` | Hackatime link (OAuth with PKCE) |
| `GET ledger` · `GET ledger/balance` | Your ledger rows and balance (admins: everyone's, `?mine=1` for their own) |
| `GET shop/items` | The catalogue (public) |
| `GET/POST shop/orders` · `POST shop/orders/:id/{cancel,fulfill,refund}` | Orders (`Idempotency-Key` header supported); admins cancel, fulfil and refund |
| `GET users` · `POST users/:id/{role,ban,unban}` | Admin only |
| `POST webhooks/ari` | Ari's signed decision webhook |

## Security

* **Sessions and CSRF.** The session is an encrypted, HttpOnly, SameSite=Lax
  cookie, reset on sign-in. Every write needs the token from `GET /session` in
  `X-CSRF-Token` or `X-CSRFToken`. The Ari webhook is the only exception: it's
  authenticated by its HMAC signature instead.
* **Sign-in.** State and nonce are single use and compared in constant time,
  the ID token's signature is checked against the provider's JWKS (with one
  refresh for key rotation), plus issuer, audience, `azp`, expiry and subject.
  `?next=` only accepts same-host paths.
* **Money.** Balances are the sum of ledger rows; there is no stored balance.
  An order locks the buyer's row, then the item's, and charges inside the same
  transaction. A ship credit is unique per project in the database, ledger
  idempotency keys are unique, and ledger and audit rows are append-only in the
  models.
* **Ari webhook.** HMAC-SHA256 over `timestamp.delivery_id.body`, a five-minute
  freshness window, one row per delivery id, and a decision only applies to a
  project that is in review and to the submission id Ari returned for it.
* **Tokens at rest.** Hackatime access tokens are encrypted with Active Record
  Encryption (`FIELD_ENCRYPTION_KEYS`).
* **Audit log.** Sign-ins, account changes, role changes, bans, ships, review
  decisions, ledger credits and every order movement write an `audit_events`
  row in the same transaction.
* **Rate limits** (Rails 8 `rate_limit`): sign-in 20/h and callback 60/h per
  IP, ships 30/h, project checks 60/h and orders 30/h per account, Hackatime
  connect 20/h per IP.

## What the Django backend has that this one doesn't

* Organizer setup console (`/app/setup`) and DB-stored settings; configure with
  environment variables and `ysws.json` instead.
* The program's own review pipeline (`reviews.mode: "own"`): reviewer panel,
  claims, drafts, fraud flags, NDA checks, reviewer pay. Shipping answers 501
  and production won't boot in that mode.
* Payout events managed in the database (events come from `ysws.json` only).
* Slack, Airtable sync, S3 uploads, project covers and shop item images
  uploads (an item's `image` is a URL you set), RSVP page, impersonation,
  feature flags, maintenance mode, the OpenAPI schema, `PROJECT_CHECKS` hooks.
* Database triggers that make the ledger and audit tables append-only even to
  raw SQL (here it's enforced in the models).
* Ledger adjustments, reviewer-flag changes and the reviewer floor check in the API.
