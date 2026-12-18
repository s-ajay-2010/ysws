.PHONY: install lint format test check migrate run frontend-install frontend-dev frontend-build

PY := .venv/bin/python
PIP := .venv/bin/pip

install:
	python3 -m venv .venv
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements/dev.txt

lint:
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .
	.venv/bin/bandit -c pyproject.toml -r apps config -q

test:
	$(PY) -m pytest

check:
	$(PY) manage.py check
	$(PY) manage.py makemigrations --check --dry-run

migrate:
	$(PY) manage.py migrate
	$(PY) manage.py createcachetable
	$(PY) manage.py sync_flags

run:
	$(PY) manage.py runserver 0.0.0.0:8000

# React app (frontend/). Dev: run `make run` and `make frontend-dev` side by side,
# then open http://localhost:5173/app/. Build: Django serves it at /app/.
frontend-install:
	cd frontend && npm ci

frontend-dev:
	cd frontend && npm run dev

frontend-build:
	cd frontend && npm run build
