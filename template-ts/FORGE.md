# Wiring `template-ts/` into the builder

Notes for `server/forge/render.py`, so the builder can offer TypeScript next
to the Django backend (`template/`). Nothing in `server/` was changed.

## When to offer it

Only when the program's `reviews.mode` is **`ari`**. This backend refuses to
boot with `"own"` (it has no review pipeline), and `blueprint.py` turns
`"other"` into `"own"`, so hide or disable the TypeScript choice for those.
The builder's default blueprint uses `"own"`.

## Copy

Everything under `template-ts/`, keeping paths, except:

| Skip | Why |
| --- | --- |
| `node_modules/` | already in `SKIP_DIRS` |
| `dist/` | build output (`npm run build`) |
| `.env` | already in `SKIP_FILES`; never ship one |
| `FORGE.md` | this file |

Keep `package-lock.json` (pinned versions), `drizzle/` (the SQL migrations
and their `meta/` journal) and `tests/`.

## Write

| File | Notes |
| --- | --- |
| `ysws.json` | at the root, next to `package.json`. Same content as for Django; read at boot, `YSWS_SPEC` overrides the path. |
| `site/index.html`, `site/app.js`, `site/app.css` | the starter site, exactly as `starter_files()` makes them. Served at `/app/`, files at `/static/site/`. |
| `README.md` | the generated one; move this backend's `README.md` to `docs/BACKEND.md`, as for Django. |

## Don't write (for TypeScript)

| File | Why |
| --- | --- |
| `.gitignore` | `GITIGNORE` in `render.py` is Python's; keep `template-ts/.gitignore` (`node_modules/`, `dist/`, `.env`). |
| `.github/workflows/ci.yml` | `CI` in `render.py` runs pytest; keep `template-ts/.github/workflows/ci.yml` (typecheck, build, test; no Postgres service needed). |

## Generated README

The steps differ from Django's (`readme()` in `render.py`):

```
npm ci && npm run build
npm run cli -- gen-key            # -> FIELD_ENCRYPTION_KEYS
npm run migrate
npm start                         # or: docker build . && docker run --env-file .env -p 8000:8000 ...
npm run cli -- make-admin <email> # after signing in once
```

There is no `manage.py`, no setup console and no `SETUP_CODE`. Events in
`ysws.json` are read at runtime, not loaded by `migrate`. The env variable
names are the same as Django's (`.env.example`).
