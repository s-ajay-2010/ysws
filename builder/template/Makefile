.PHONY: install lint format test check migrate run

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
