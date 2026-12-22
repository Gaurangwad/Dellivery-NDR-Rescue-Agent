PY ?= .venv/bin/python
ifeq ($(OS),Windows_NT)
PY = .venv/Scripts/python.exe
endif

.PHONY: install dev demo web web-dev test chaos lint typecheck check migrate eval probe

install:
	$(PY) -m pip install -e ".[dev]"

dev:
	$(PY) -m uvicorn app.main:app --reload --port 8000

demo:  # UI + API against the in-memory fake TMS (no key needed); run `make web` first
	TMS_FAKE=true DATABASE_URL=sqlite+aiosqlite:///./data/demo.db $(PY) -m uvicorn app.main:app --port 8000

web:  # build the React app into web/dist (served by FastAPI)
	cd web && npm ci --no-audit --no-fund && npm run build

web-dev:  # Vite dev server on :5173, proxying /api to :8000
	cd web && npm run dev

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
