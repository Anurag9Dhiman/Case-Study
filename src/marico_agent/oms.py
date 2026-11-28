"""Distributor Order Management System integration.

Stands in for the real OMS/DMS (SAP, Botree, Unicommerce...) by writing each
accepted record as an inspectable JSON document. The *delivery semantics*
around it are not mocked, because they are where real integrations fail.

The failure that matters: the retailer has already said yes and been told the
order is placed. That sentence cannot be taken back. If the OMS write then
fails, the order must not evaporate - a confirmed order the distributor never
receives is the worst outcome this system can produce, worse than refusing
the order outright, because nobody finds out until the retailer complains.

So delivery is:

1. **Idempotent.** Keyed on order_id. Re-posting the same order returns the
   original reference instead of creating a duplicate. Retries are therefore
   always safe, which is what makes (2) possible.
2. **Retried** with jittered backoff on transient failure.
3. **Never lost.** If delivery still fails, the record goes to a durable
   outbox and is reported as `queued`, not as success. `drain_outbox()`
   replays it later. The agent is told the truth either way.
"""
from __future__ import annotations

import json
import os
import random
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT

OUT = ROOT / "out" / "orders"
OUTBOX = ROOT / "out" / "outbox"

MAX_ATTEMPTS = 3
BACKOFF_BASE_S = 0.2

# Set MARICO_OMS_FAIL=1 to simulate an OMS outage and exercise the outbox.
# Used by tests/test_guardrails.py; harmless in normal operation.
_FAIL_ENV = "MARICO_OMS_FAIL"


class OMSUnavailable(RuntimeError):
    pass


def _write(record: dict) -> Path:
    """The one call that stands in for the real OMS API."""
    if os.getenv(_FAIL_ENV) == "1":
        raise OMSUnavailable("simulated OMS outage")
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{record['order_id']}.json"
    path.write_text(json.dumps(record, indent=2, default=str))
    return path


def post_order(record: dict) -> dict:
    oid = record.get("order_id")
    if not oid:
        return {"ok": False, "error": "no_order_id",
                "message": "Refusing to post an order without an id."}

    # 1. Idempotency. Same order_id, same order - never a duplicate line in
    #    the distributor's book because a retry happened to succeed twice.
    existing = OUT / f"{oid}.json"
    if existing.exists():
        return {"ok": True, "oms_reference": oid, "duplicate": True,
                "persisted_to": str(existing),
                "accepted_lines": len(record.get("lines", [])),
                "message": "Order was already delivered; returning the original reference."}

    # 2. Retry transient failures.
    last: Exception | None = None
    for attempt in range(MAX_ATTEMPTS):
        try:
            path = _write(record)
            return {"ok": True, "oms_reference": oid, "duplicate": False,
                    "persisted_to": str(path),
                    "accepted_lines": len(record.get("lines", [])),
                    "attempts": attempt + 1}
        except Exception as e:  # noqa: BLE001
            last = e
            if attempt < MAX_ATTEMPTS - 1:
                time.sleep(BACKOFF_BASE_S * (2 ** attempt) + random.uniform(0, 0.1))

    # 3. Never lose a confirmed order.
    OUTBOX.mkdir(parents=True, exist_ok=True)
    qp = OUTBOX / f"{oid}.json"
    qp.write_text(json.dumps({
        "queued_utc": datetime.now(timezone.utc).isoformat(),
        "last_error": f"{type(last).__name__}: {last}",
        "record": record,
    }, indent=2, default=str))
    return {
        "ok": False, "queued": True, "error": "oms_unavailable",
        "oms_reference": oid, "queued_to": str(qp),
        "last_error": f"{type(last).__name__}: {last}",
        "message": (
            "The order is captured and safely queued, but the distributor system did "
            "not acknowledge it. Tell the retailer the order is placed and that the "
            "confirmation message may take a little longer than usual. Do NOT re-take "
            "the order and do NOT imply it failed."
        ),
    }


def drain_outbox() -> dict:
    """Replay queued orders once the OMS is back. Safe to run repeatedly."""
    if not OUTBOX.exists():
        return {"pending": 0, "delivered": 0, "still_failing": 0}
    delivered, failed = [], []
    for qp in sorted(OUTBOX.glob("*.json")):
        payload = json.loads(qp.read_text())
        res = post_order(payload["record"])
        if res.get("ok"):
            qp.unlink()
            delivered.append(res["oms_reference"])
        else:
            failed.append(qp.stem)
    return {"pending": len(delivered) + len(failed),
            "delivered": len(delivered), "still_failing": len(failed),
            "delivered_ids": delivered, "failing_ids": failed}
