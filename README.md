# Dellivery NDR Rescue Agent

AI agent that rescues failed cash-on-delivery shipments (NDRs) for Dellivery: it reaches the
customer on a WhatsApp-style chat in their own language, fixes the delivery problem, and writes
the result back to Dellivery's TMS.

> Work in progress. Phase 1 (discovery) is under way: see `docs/`.

- `docs/tms_observed.md`: how the TMS sandbox really behaves (probed, not guessed)
- `docs/decisions.md`: ADR log
- `scripts/probe_tms.py`: re-run the TMS probe (`python scripts/probe_tms.py`)
