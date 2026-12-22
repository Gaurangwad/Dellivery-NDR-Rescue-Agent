# Deploying

The service is one always-on container: the API, the built web UI, and three background loops
(reminder scheduler, NDR poller, outbox drainer). It needs Postgres in production. It must not
sleep or scale to zero, and it must run as one instance (the per-AWB lock and the live-update
bus are in-process; ADR-020).

## Render (blueprint in `render.yaml`)

1. Render dashboard: **New > Blueprint**, pick this GitHub repository.
2. Render shows what it will create: the `ndr-rescue` web service (Docker, starter plan) and
   the `ndr-db` Postgres database. It generates `PII_ENCRYPTION_KEY`, `CONSOLE_TOKEN` and
   `TMS_WEBHOOK_TOKEN`, and asks for:
   - `TMS_API_KEY`: a sandbox tenant key (`POST /v1/sandbox/tenants`).
   - `LLM_API_KEY`: optional (Groq). Without it the bot runs on rules and templates.
3. Apply. The first build takes a few minutes. Migrations run on start (`alembic upgrade head`).
4. Check `https://<service>.onrender.com/healthz`: it should show `"ok": true, "db": true`.
5. Open `/console`. It asks for the console token: copy `CONSOLE_TOKEN` from the service's
   Environment tab.

`PUBLIC_BASE_URL` defaults to Render's own URL, so chat links and the webhook URL are right
without setting it.

**Keep `PII_ENCRYPTION_KEY` stable.** Changing it makes the stored names, phones and addresses
unreadable.

## Anywhere else

Any host that runs a Dockerfile and keeps it running works (Fly.io, Railway, a VM). Set at least:

| Variable | Value |
|---|---|
| `APP_ENV` | `prod`: refuses to start without the two secrets below |
| `DATABASE_URL` | Postgres URL; `postgres://...?sslmode=require` is accepted as is |
| `PII_ENCRYPTION_KEY` | a Fernet key, or any 32+ character secret |
| `CONSOLE_TOKEN` | 16+ characters |
| `TMS_API_KEY` | sandbox tenant key |
| `EVAL_HOOKS_ENABLED` | `true` for the grader's endpoints |
| `PUBLIC_BASE_URL` | the public https URL |
| `TMS_WEBHOOK_TOKEN`, `TMS_REGISTER_WEBHOOK=true` | optional: webhook intake in addition to polling |

The container listens on `$PORT` (default 8000) and runs one worker.

## Smoke test after a deploy

```bash
BASE=https://<service>.onrender.com
curl -s $BASE/healthz
curl -s -X POST $BASE/api/eval/conversations -H 'content-type: application/json' \
  -d '{"awb":"<an open AWB from GET /v1/ndr>","tms_api_key":"<your tenant key>"}'
```

Then open `$BASE/console`, press **+ Test NDR**, and reply in the chat tab it opens.
