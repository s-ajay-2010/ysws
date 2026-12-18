# Runbook

## Boot and migrations

1. `cp .env.example .env` and fill secrets.
2. `make install`
3. `make migrate` (runs `migrate`, `createcachetable`, `sync_flags`).
4. `make run` (the development server). Production runs on Vercel.

Never run migrations on app boot. Migrations are a separate step.

## Health

- `GET /api/v1/health` checks database and cache.
- `GET /healthz` liveness probe.

## Maintenance mode

Set `MAINTENANCE_MODE=true` and restart. State-changing requests return 503
except exempt paths (`/django-admin/`, health, webhooks, slack, auth).

## Common tasks

- Seed local data: `python manage.py seed`
- Sync Airtable: `python manage.py sync_airtable`
- Sync waffle flags: `python manage.py sync_flags`

## Troubleshooting

- 403 on shop: check `ENABLE_SHOP` and the `shop_open` waffle flag.
- Webhook failures: verify Ari/Slack signing secrets and clock skew.
- Database cache: ensure `createcachetable` ran or set `REDIS_URL`.
