"""Mock distributor Order Management System sink.

Stands in for the real OMS/DMS integration. Writes each accepted record as a
JSON document under out/orders/ so the structured output is inspectable.
"""
from __future__ import annotations

import json
from pathlib import Path

from .config import ROOT

OUT = ROOT / "out" / "orders"


def post_order(record: dict) -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    oid = record.get("order_id") or "UNCONFIRMED"
    path = OUT / f"{oid}.json"
    path.write_text(json.dumps(record, indent=2, default=str))
    return {"ok": True, "oms_reference": oid, "persisted_to": str(path),
            "accepted_lines": len(record.get("lines", []))}
