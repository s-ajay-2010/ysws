.PHONY: install test lint web-install web-dev web-build run template-test

# The builder reuses one virtualenv for its own server and for testing the
# template backend it generates from.
PY := .venv/bin/python

install:
	python3 -m venv .venv
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -r server/requirements-dev.txt -r template/requirements/dev.txt

test: template-test
	cd server && DEBUG=1 ../$(PY) -m pytest

template-test:
	cd template && ../$(PY) -m pytest

lint:
	$(PY) -m ruff check server template
	$(PY) -m ruff format --check server template
	cd web && npm run lint

run:
	cd server && DEBUG=1 ../$(PY) manage.py migrate -v0 && DEBUG=1 ../$(PY) manage.py runserver 127.0.0.1:8100

web-install:
	cd web && npm ci

web-dev:
	cd web && npm run dev

web-build:
	cd web && npm run build
