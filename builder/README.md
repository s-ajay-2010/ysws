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
| Payouts | Currency, rate per approved hour, hour cap; **quality score** multiplier (range and default), **first-ship bonus**, **streak bonus** (step and cap), **reviewer pay** per review |
| Events | **Limited-time events**, each with its own multiplier for shipped hours and for reviewer pay |
| Reviews | Hack Club's Ari, or **their own reviewers**: a **fraud check, 1st pass and 2nd pass in any order** (fraud optional; the 1st and 2nd pass are always two different reviewers), claim cap (minutes or hours; the panel also hands a claim back when its reviewer closes the tab), how long unsaved reviews are kept in the reviewer’s browser, **fraud flag** thresholds |
| Ship rules | Required / capped languages, source files, minimum hours, start date |
| Extras | Verified accounts only, open sign-ups, shop, Slack, Airtable |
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
- **Payout multipliers** (`apps/ledger/payouts.py`): quality × first ship ×
  streak × running events, with the breakdown stored on each ledger row.
- **Payout events** (`PayoutEvent`): seeded from `ysws.json` on migrate,
  managed at `/api/v1/admin/payout-events`, shown publicly at `/api/v1/payouts`.
- **Reviewer pay**: a `review_pay` ledger credit per completed review, with
  events' reviewer multipliers.
- `manage.py promote_admin` to make the first admin.

## Layout

```
builder/
  server/     the builder's API (Django): blueprint checks, file rendering,
              GitHub OAuth + repo creation, zip download
  web/        the builder's site (Vite + React + Tailwind)
  template/   the backend every generated repo starts from (with its tests)
```

## Run it locally

```bash
cd builder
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

## Deploy

Build the site (`make web-build`); Django serves it with the API. Set the
variables in [`.env.example`](.env.example) and run
`gunicorn builder_site.wsgi` from `server/` after `manage.py migrate` (the
database only holds sessions). The GitHub token a visitor grants stays in the
server-side session, encrypted, and is gone when the session ends.
