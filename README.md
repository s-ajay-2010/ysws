# YSWS Builder

A site where a You Ship, We Ship organizer picks how their program should work
(currency and payouts, multipliers, limited-time events, who reviews and in what
order, ship rules, extras) and gets a ready-to-deploy backend for it: in a new
GitHub repository created for them, or as a zip. Then they only have to build
the frontend.

## What an organizer chooses

| Step | Choices |
| --- | --- |
| Program | Name, short id, tagline, track, Slack channel, contact email |
| Payouts | Currency, rate per approved hour, hour cap, **reviewer pay**; **payout blocks dragged into order**: quality score, first-ship bonus, streak bonus, events, flat bonuses (every ship or first only) and a cap, with a live “what a ship earns” preview |
| Events | **Limited-time events**, each with its own multiplier for shipped hours and for reviewer pay |
| Reviews | Hack Club's Ari, or **their own reviewers**: a **drag-and-drop pipeline** of the fraud check, 1st and 2nd pass and **custom stages** (checks or full reviews, optionally admins only), the 1st and 2nd pass always two different reviewers; claim cap; how long unsaved reviews are kept; **fraud flag** thresholds; or **another review platform**: paste or upload its API docs (Markdown) and an AI model (Kimi K3.1 Pro by default) works out the submit endpoint, field mapping, webhooks or polling, status mapping, env vars and next steps |
| Ship rules | Required / capped languages, source files, minimum hours, start date |
| Ship form | **Extra questions** participants answer when shipping (short/long text, link, number, checkbox, dropdown), required or not, dragged into order |
| Extras | Verified accounts only, open sign-ups, shop, Slack, Airtable |
| Starter site | Optional **participant site** generated into the repo (`site/`, served at `/app/`): accent colour, logo, theme, headline, which sections show, with a **live preview** (desktop or phone, signed in or out) |
| Create | Connect GitHub, pick the owner (them or an org) and repo name, create; or download a zip |

Organizers sign in with Hack Club Auth (one builder account per person) and
must have signed the current Hack Club NDA (checked through the Hack Club NDA
service; the check fails closed). **My backends** lists everything they've
generated, with the GitHub repository or zip, and reopens any of them in the
builder to change and generate again.

A live summary shows the backend as it takes shape: its payouts, its review
order, every endpoint it will have and its `ysws.json`. Choices are checked
with the generated backend's own validators, so what the builder accepts boots.

## What they get

A Django 5.2 + DRF backend (from [`template/`](template/), the full-site backend
plus the features below) with their choices in `ysws.json`, a README with
deploy steps, a `.env.example`, CI and the full test suite. On top of the full
site's backend it has:

- **Own review pipeline** (`apps/reviewing`): one pass per stage in the chosen
  order; claims released when the reviewer closes the tab and capped by the claim time; unsaved reviews saved on the server for the chosen time (so they follow a reviewer to another device); optionally only reviewers who signed the Hack Club NDA; nobody reviews their own project; the 1st and 2nd
  pass by different people; "changes" or "reject" ends the round; approving
  the last pass pays the ship with the hours and quality score of the latest
  approving pass. API at `/api/v1/review/` and a built-in reviewer panel at
  `/review`.
- **Fraud flags** at ship time: hours per day, hours per source file,
  untrusted Hackatime accounts, repositories shipped by someone else, checks
  that couldn't finish.
- **Payout blocks** (`apps/ledger/payouts.py`), applied in the program's order
  to the running amount (multipliers scale it, bonuses add, a cap clamps):
  quality × first ship ×
  streak × running events, with the breakdown stored on each ledger row.
- **Payout events** (`PayoutEvent`): seeded from `ysws.json` on migrate,
  managed at `/api/v1/admin/payout-events`, shown publicly at `/api/v1/payouts`.
- **Reviewer pay**: a `review_pay` ledger credit per completed review, with
  events' reviewer multipliers.
- `manage.py promote_admin` to make the first admin.

## Layout

```
server/       the builder's API (Django): blueprint checks, file rendering,
              GitHub OAuth + repo creation, zip download
web/          the builder's site (Vite + React + Tailwind)
template/     the backend every generated repo starts from (with its tests)
api/          the Vercel entry point (one Python function for /api/*)
```

## Run it locally

```bash
make install && make web-install
make run        # API on :8100
make web-dev    # site on :5174, proxying /api to :8100
```

Open http://localhost:5174. Locally (DEBUG) there's a "Sign in as a dev
organizer" button; without `NDA_API_BASE` the organizer NDA check is skipped.
Without GitHub credentials the last step offers the zip only. To create repositories, register a GitHub OAuth app with the
callback `http://localhost:5174/api/github/callback` and set
`GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` and
`BUILDER_PUBLIC_URL=http://localhost:5174` before `make run`.

```bash
make test       # template backend tests, then the builder's own
make lint
```

## Deploy (Vercel + Supabase)

The builder runs on Vercel from the root of this repository
([`vercel.json`](vercel.json), live at https://ysws-builder.vercel.app): the site is built from `web/` and
served by Vercel's CDN; `/api/*` goes to one Python function
([`api/index.py`](api/index.py)) that runs the Django app and migrates the
database on a cold start (under a Postgres advisory lock).

The database is Supabase Postgres through its transaction pooler (port 6543):
no persistent connections, server-side cursors or prepared statements. The
builder's tables get row-level security switched on, so Supabase's Data API
can't read them; the app itself connects as their owner.

Environment variables (Vercel project settings):

| Variable | What |
| --- | --- |
| `DATABASE_URL` | Supabase transaction pooler URL (or `POSTGRES_URL` from the Supabase integration) |
| `BUILDER_SECRET_KEY` | Long random string |
| `HACKCLUB_CLIENT_ID`, `HACKCLUB_CLIENT_SECRET` | Hack Club Auth app; callback `https://<domain>/api/auth/callback` |
| `NDA_API_BASE` | The Hack Club NDA service; until it's set nobody gets in (the check fails closed) |
| `NDA_SIGN_URL` | Optional: where to sign the NDA |
| `LLM_API_KEY` (+ `LLM_BASE_URL`, `LLM_MODEL`) | Optional: turns on the review-platform doc analyzer. Any OpenAI-compatible endpoint; default NVIDIA's free Kimi K3.1 Pro (`https://integrate.api.nvidia.com/v1`, key from build.nvidia.com); limit per account with `PLATFORM_ANALYSES_PER_HOUR` (default 10) |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | GitHub OAuth app; callback `https://<domain>/api/github/callback` |

`BUILDER_PUBLIC_URL` defaults to the production domain and allowed hosts
include Vercel's own, so nothing else is needed.

The site has a light / dark / system theme switch (header and account menu),
remembered per browser.
