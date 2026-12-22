"""Per-brand policy loaded from config/brands.yaml (G2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.agent.dates import SLOTS, WINDOW_DAYS

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "brands.yaml"


@dataclass(frozen=True)
class BrandPolicy:
    name: str
    display_name: str
    allow_prepaid: bool = True
    reattempt_days: int = WINDOW_DAYS
    allowed_slots: tuple[str, ...] = SLOTS
    max_unclear: int = 2
    extra: dict[str, Any] = field(default_factory=dict)


@lru_cache
def _load(path: str) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        return {}
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def policy_for(brand: str, path: Path = CONFIG_PATH) -> BrandPolicy:
    data = _load(str(path))
    merged: dict[str, Any] = dict(data.get("default") or {})
    brands = data.get("brands") or {}
    lookup = {k.lower(): v for k, v in brands.items()}
    merged.update(lookup.get((brand or "").lower()) or {})
    slots = tuple(s for s in merged.get("allowed_slots", SLOTS) if s in SLOTS) or SLOTS
    return BrandPolicy(
        name=brand,
        display_name=str(merged.get("display_name") or brand or "your brand"),
        allow_prepaid=bool(merged.get("allow_prepaid", True)),
        reattempt_days=max(0, min(WINDOW_DAYS, int(merged.get("reattempt_days", WINDOW_DAYS)))),
        allowed_slots=slots,
        max_unclear=int(merged.get("max_unclear", 2)),
        extra={
            k: v
            for k, v in merged.items()
            if k not in {"display_name", "allow_prepaid", "reattempt_days", "allowed_slots", "max_unclear"}
        },
    )


def all_policies(path: Path = CONFIG_PATH) -> list[dict[str, Any]]:
    """Every configured brand's effective policy (defaults merged), for the console."""
    data = _load(str(path))
    names = list((data.get("brands") or {}).keys())
    out = []
    for name in [*names, "(any other brand)"]:
        p = policy_for("" if name.startswith("(") else name, path)
        out.append(
            {
                "brand": name,
                "display_name": p.display_name
                if not name.startswith("(")
                else "brand name as sent by the TMS",
                "allow_prepaid": p.allow_prepaid,
                "reattempt_days": p.reattempt_days,
                "allowed_slots": list(p.allowed_slots),
                "max_unclear": p.max_unclear,
                **p.extra,
            }
        )
    return out
