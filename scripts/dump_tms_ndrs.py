"""Dump every open NDR event from a fresh sandbox tenant to data/tms_seed_ndrs.json.

Used during discovery to compare the TMS seed data with the pack. Throttles itself
to ~25 requests/minute and retries 429/5xx.

Usage: python scripts/dump_tms_ndrs.py [--key tms_...] [--per-page 50]
"""

from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path

import httpx

BASE = "https://d2fx6o52qv8n2b.cloudfront.net"
MIN_INTERVAL = 60 / 25


def get(client: httpx.Client, path: str, **params: str | int) -> httpx.Response:
    for attempt in range(8):
        resp = client.get(path, params=params)
        time.sleep(MIN_INTERVAL)
        if resp.status_code == 429:
            time.sleep(float(resp.headers.get("Retry-After", "5")))
            continue
        if resp.status_code >= 500:
            time.sleep(min(30, 2**attempt) * random.random())
            continue
        return resp
    raise RuntimeError(f"gave up on {path}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key")
    ap.add_argument("--per-page", type=int, default=50)
    ap.add_argument("--out", default="data/tms_seed_ndrs.json")
    args = ap.parse_args()

    key = args.key
    if not key:
        r = httpx.post(f"{BASE}/v1/sandbox/tenants", json={"name": "fde-dump"}, timeout=20)
        r.raise_for_status()
        key = r.json()["api_key"]
    with httpx.Client(base_url=BASE, headers={"Authorization": f"Bearer {key}"}, timeout=20) as c:
        events: list[dict[str, object]] = []
        page: int | None = 1
        pages = 0
        while page is not None:
            body = get(c, "/v1/ndr", status="open", page=page, per_page=args.per_page).json()
            events.extend(body["data"])
            pages += 1
            print(
                f"page {page}: {len(body['data'])} (per_page={body.get('per_page')}, total={body.get('total')})"
            )
            page = body.get("next_page")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(events, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {len(events)} events from {pages} pages to {args.out}")


if __name__ == "__main__":
    main()
