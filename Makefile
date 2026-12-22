PY ?= .venv/bin/python
ifeq ($(OS),Windows_NT)
PY = .venv/Scripts/python.exe
endif

.PHONY: install dev test chaos lint typecheck check migrate eval probe

install:
	$(PY) -m pip install -e ".[dev]"

dev:
	$(PY) -m uvicorn app.main:app --reload --port 8000

test:
	$(PY) -m pytest -q

chaos:
	$(PY) -m pytest -q -s -m chaos

lint:
	$(PY) -m ruff check app tests scripts
	$(PY) -m ruff format --check app tests scripts

typecheck:
	$(PY) -m mypy

check: lint typecheck test

migrate:
	$(PY) -m alembic upgrade head

eval:
	$(PY) -m scripts.run_eval $(ARGS)

probe:
	$(PY) scripts/probe_tms.py
