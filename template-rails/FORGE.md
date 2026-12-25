# How the YSWS builder turns this folder into a backend

For whoever wires the Rails option into the builder (`server/forge/render.py`).
It works like the Django template: copy the folder, then add `ysws.json` and,
optionally, the starter site.

## Copy

Every file under `template-rails/`, keeping paths, **except**:

| Skip | Why |
| --- | --- |
| `FORGE.md` | This note, for the builder only |
| `log/*`, `tmp/*` (keep `log/.keep`, `tmp/.keep`) | Runtime output |
| `vendor/bundle/`, `.bundle/` | Locally installed gems |
| `.env`, `.env.*` except `.env.example` | Local secrets |
| `config/master.key`, `config/credentials.yml.enc` | Not used; never ship one if a developer created it |
| `node_modules/`, `.DS_Store` | Noise |

Keep `Gemfile.lock` (pins the exact gem versions the tests ran on),
`db/schema.rb`, `bin/*` (executable bits matter: `bin/rails`,
`bin/docker-entrypoint`) and `.gitignore`.

The repo's `README.md` here is written for the generated project. If the
builder writes its own README, move this one to `docs/BACKEND.md`, the same as
the Django template.

## Add

| Path in the output | What |
| --- | --- |
| `ysws.json` | At the project root, the **same file** the builder writes for Django (`to_ysws()`), unchanged. `lib/ysws/spec.rb` validates it at boot with the Django schema and defaults. `YSWS_SPEC` can point elsewhere. |
| `site/index.html`, `site/app.js`, `site/app.css` | The starter site, if the frontend is enabled. Served at `/app/` and `/static/site/`, like Django. The starter's `/static/site/...` URLs work as-is. |

## Things to know

* **Reviews:** Rails supports `reviews.mode: "ari"` only. Offer Rails only when
  the program uses Ari (or show a warning). With `"own"`, ships answer 501 and
  production refuses to boot.
* **`ysws.json` "env":** Same handling as Django: each key becomes an
  environment default; a real variable wins. Lists join with commas and
  booleans become `true`/`false`.
* **Env names that differ from Django:** `SECRET_KEY` becomes `SECRET_KEY_BASE`.
  `DJANGO_ALLOWED_HOSTS` becomes `ALLOWED_HOSTS`. `DJANGO_*`, `SETUP_CODE`,
  S3, Slack, Airtable and RSVP variables are unused. The rest
  (`HACKCLUB_*`, `HACKATIME_*`, `ARI_*`, `PROGRAM_*`, `CURRENCY_*`, ship rules,
  `FIELD_ENCRYPTION_KEYS`) keep their names. `FIELD_ENCRYPTION_KEYS` is any
  long random string here (`bin/rails ysws:generate_key`), not a Fernet key.
* **Default port** is 3000, not 8000. Redirect-URI defaults in `.env.example`
  use `http://localhost:3000`.
* **Generated README / CI:** run `bundle install`, `bin/rails db:prepare`,
  `bin/rails server`. Tests: `bin/rails db:schema:load && bin/rails test` with
  `RAILS_ENV=test` and a PostgreSQL service. A CI job needs Ruby 3.4 and
  Postgres.
* **Gitignore:** the folder ships its own `.gitignore`. If the builder writes
  one (as it does for Django), use the Rails one instead of the Python one.
