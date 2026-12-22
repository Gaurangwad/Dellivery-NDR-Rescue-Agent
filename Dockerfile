# --- web UI: customer chat (/chat/<id>) and ops console (/console) ---
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# --- API + background jobs, serving the built UI ---
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml README.md ./
COPY app ./app
COPY config ./config
RUN pip install .

COPY alembic.ini ./
COPY alembic ./alembic
COPY scripts ./scripts
COPY --from=web /web/dist ./web/dist

RUN useradd --create-home --uid 10001 ndr && mkdir -p /app/data && chown ndr /app/data
USER ndr

EXPOSE 8000
# Migrate (no-op on SQLite, which create_all handles) then serve. One worker: the reminder
# scheduler, poller and outbox drainer run in-process (ADR-020: not serverless).
CMD ["sh", "-c", "case \"$DATABASE_URL\" in postgres*) alembic upgrade head;; esac; exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
