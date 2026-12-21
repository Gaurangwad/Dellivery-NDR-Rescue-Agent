# Dellivery NDR Rescue Agent

AI agent that rescues failed cash-on-delivery shipments (NDRs) for Dellivery: it reaches the
customer on a WhatsApp-style chat in their own language, fixes the delivery problem, and writes
the result back to Dellivery's TMS.

> Work in progress. Phase 1 (discovery) is done; Phase 2 (foundation) is next.

## Docs
- [`docs/discovery.md`](docs/discovery.md): users, today's process, success metrics, scope, risks, assumptions
- [`docs/pack_analysis.md`](docs/pack_analysis.md): schemas, distributions, transcript requirements, edge cases
- [`docs/tms_observed.md`](docs/tms_observed.md): how the TMS sandbox really behaves (probed, not guessed)
- [`docs/decisions.md`](docs/decisions.md): ADR log

## Scripts
- `python scripts/probe_tms.py`: re-run the TMS probe (about 8 minutes; stays under the rate limit)
- `python scripts/probe_tms.py --only-extra`: follow-up experiments only
- `python scripts/dump_tms_ndrs.py`: dump a fresh tenant's 2,000 seeded NDRs to `data/`

## Input pack
Put `dellivery_pack_v1.1.zip` in `pack/` and unzip it there. The pack is not committed.
