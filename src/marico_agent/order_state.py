"""Order cart state machine.

Owns the one source of truth for what is in the order. Handles CS04 (quantity
changed mid-call), CS13 (stock constraint), CS17 (read-back correction) and the
rule that confirmation is invalidated by any subsequent edit.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

from .business_logic import sanity_check_quantity
from .data_layer import Repo
from .demand_signal import LostDemandLedger

Status = Literal["draft", "awaiting_confirmation", "confirmed", "cancelled"]


@dataclass
class Line:
    sku_id: str
    label: str
    units: int
    unit_price_inr: float
    selling_unit: str
    available_units: int

    @property
    def line_value_inr(self) -> float:
        return round(self.units * self.unit_price_inr, 2)

    def as_dict(self) -> dict:
        return {
            "sku_id": self.sku_id, "product": self.label, "quantity_units": self.units,
            "selling_unit": self.selling_unit,
            "distributor_billing_price_inr": self.unit_price_inr,
            "line_value_inr": self.line_value_inr,
        }


@dataclass
class OrderState:
    repo: Repo
    retailer_id: str
    lines: dict[str, Line] = field(default_factory=dict)
    status: Status = "draft"
    events: list[dict] = field(default_factory=list)
    complaints: list[dict] = field(default_factory=list)
    callbacks: list[dict] = field(default_factory=list)
    escalations: list[dict] = field(default_factory=list)
    insights: list[dict] = field(default_factory=list)
    dnc_requested: bool = False
    order_id: str | None = None
    # Demand the distributor could not supply. A refusal is not just a dead
    # end on the call - it is the only place this signal is ever captured.
    lost_demand: LostDemandLedger = field(default_factory=LostDemandLedger)

    def _log(self, kind: str, **kw):
        self.events.append({"ts": datetime.now(timezone.utc).isoformat(), "event": kind, **kw})

    # -- editing invalidates any pending confirmation -----------------------
    def _touch(self):
        if self.status == "awaiting_confirmation":
            self.status = "draft"

    @property
    def retailer(self) -> dict:
        return self.repo.retailer(self.retailer_id)

    @property
    def distributor_id(self) -> str:
        return self.retailer["Distributor_ID"]

    def order_value_inr(self) -> float:
        return round(sum(l.line_value_inr for l in self.lines.values()), 2)

    # -- core mutation ------------------------------------------------------
    # A confirmed order is a committed document. It has been handed to the
    # distributor OMS and the retailer has given an explicit yes to exactly
    # those lines. Editing it afterwards would silently desynchronise the
    # record we submitted from the record we hold - the retailer agreed to
    # one order and the distributor ships another.
    #
    # Found by tests/test_properties.py: _touch() only downgraded
    # awaiting_confirmation -> draft, so a post-confirmation set_line
    # mutated a confirmed order and left the status reading "confirmed".
    # An amendment is a NEW order, not an edit to a closed one.
    def _reject_if_closed(self, action: str) -> dict | None:
        if self.status == "confirmed":
            return {
                "ok": False, "error": "order_already_confirmed",
                "order_id": self.order_id,
                "message": (
                    f"Order {self.order_id} is already confirmed and submitted; it "
                    f"cannot be {action}. Tell the retailer the first order stands, "
                    f"and that anything further goes as a separate order."
                ),
            }
        if self.status == "cancelled":
            return {
                "ok": False, "error": "order_cancelled",
                "message": ("This call's order was cancelled. Do not reopen it; "
                            "start a fresh order only if the retailer asks."),
            }
        return None

    def set_line(self, sku_id: str, units: int) -> dict:
        """Add or REPLACE a line. Replace semantics make CS04/CS17 correct by design."""
        closed = self._reject_if_closed("added to")
        if closed:
            return closed
        p = self.repo.product(sku_id)
        if p is None:
            return {"ok": False, "error": "unknown_sku", "sku_id": sku_id}

        stock = self.repo.stock(self.distributor_id, sku_id)
        avail = stock["available_units"]
        # Verdict computed up front: the lost-demand ledger needs it even on
        # the refusal paths, so a mis-heard number cannot pollute the forecast.
        qsanity = sanity_check_quantity(self.repo, self.retailer_id, sku_id, units)
        _ceiling = qsanity.get("avg_monthly_units")

        if units <= 0:
            return self.remove_line(sku_id)

        if avail <= 0:
            self._log("rejected_out_of_stock", sku_id=sku_id, requested=units)
            self.lost_demand.record(
                retailer_id=self.retailer_id, distributor_id=self.distributor_id,
                sku_id=sku_id, label=self.repo.product_label(sku_id),
                requested_units=units, available_units=0,
                unit_price_inr=float(p["Distributor_Billing_Price_INR"]),
                reason="out_of_stock", plausible=qsanity["plausible"],
                credible_ceiling=_ceiling)
            return {
                "ok": False, "error": "out_of_stock", "sku_id": sku_id,
                "label": self.repo.product_label(sku_id), "available_units": 0,
                "message": (
                    f"{self.repo.product_label(sku_id)} is out of stock at "
                    f"{self.distributor_id}. It cannot be added. Tell the retailer plainly "
                    f"and offer one relevant in-stock alternative, without pressure."
                ),
            }

        if units > avail:
            self._log("capped_by_stock", sku_id=sku_id, requested=units, available=avail)
            self.lost_demand.record(
                retailer_id=self.retailer_id, distributor_id=self.distributor_id,
                sku_id=sku_id, label=self.repo.product_label(sku_id),
                requested_units=units, available_units=avail,
                unit_price_inr=float(p["Distributor_Billing_Price_INR"]),
                reason="insufficient_stock", plausible=qsanity["plausible"],
                credible_ceiling=_ceiling)
            return {
                "ok": False, "error": "insufficient_stock", "sku_id": sku_id,
                "label": self.repo.product_label(sku_id),
                "requested_units": units, "available_units": avail,
                "message": (
                    f"Only {avail} units of {self.repo.product_label(sku_id)} are available "
                    f"at {self.distributor_id}, against {units} requested. State the available "
                    f"quantity and ask whether to take {avail} now or wait for replenishment. "
                    f"Do not add more than {avail}."
                ),
            }

        sanity = qsanity
        prev = self.lines.get(sku_id)
        self.lines[sku_id] = Line(
            sku_id=sku_id, label=self.repo.product_label(sku_id), units=int(units),
            unit_price_inr=float(p["Distributor_Billing_Price_INR"]),
            selling_unit=str(p["Selling_Unit"]), available_units=avail,
        )
        self._touch()
        self._log("line_set", sku_id=sku_id, units=units,
                  previous_units=prev.units if prev else None)
        return {
            "ok": True, "action": "updated" if prev else "added", "sku_id": sku_id,
            "label": self.lines[sku_id].label, "units": int(units),
            "previous_units": prev.units if prev else None,
            "line_value_inr": self.lines[sku_id].line_value_inr,
            "order_value_inr": self.order_value_inr(),
            "sanity_warning": None if sanity["plausible"] else sanity["message"],
        }

    def remove_line(self, sku_id: str) -> dict:
        closed = self._reject_if_closed("changed")
        if closed:
            return closed
        if sku_id not in self.lines:
            return {"ok": False, "error": "not_in_order", "sku_id": sku_id}
        removed = self.lines.pop(sku_id)
        self._touch()
        self._log("line_removed", sku_id=sku_id)
        return {"ok": True, "action": "removed", "sku_id": sku_id, "label": removed.label,
                "order_value_inr": self.order_value_inr()}

    # -- confirmation flow --------------------------------------------------
    def summary(self) -> dict:
        return {
            "retailer_id": self.retailer_id,
            "retailer_name": self.retailer["Retailer_Name"],
            "distributor_id": self.distributor_id,
            "lines": [l.as_dict() for l in self.lines.values()],
            "line_count": len(self.lines),
            "order_value_inr": self.order_value_inr(),
            "status": self.status,
        }

    def request_confirmation(self) -> dict:
        closed = self._reject_if_closed("re-read for confirmation")
        if closed:
            return closed
        if not self.lines:
            return {"ok": False, "error": "empty_order",
                    "message": "There is nothing in the order to confirm."}
        self.status = "awaiting_confirmation"
        self._log("confirmation_requested")
        s = self.summary()
        s["ok"] = True
        s["instruction"] = (
            "Read every line back to the retailer in their language - product, pack size "
            "and quantity - then state the total order value and ask for an explicit yes "
            "before calling confirm_order."
        )
        return s

    def confirm(self) -> dict:
        if self.status != "awaiting_confirmation":
            return {
                "ok": False, "error": "not_read_back",
                "message": ("The order has not been read back since it was last changed. "
                            "Call summarise_order_for_readback first, then confirm."),
            }
        if not self.lines:
            return {"ok": False, "error": "empty_order"}
        self.status = "confirmed"
        self.order_id = f"ORD-{uuid.uuid4().hex[:10].upper()}"
        self._log("order_confirmed", order_id=self.order_id)
        return {"ok": True, **self.to_order_record()}

    def cancel(self, reason: str = "retailer_declined") -> dict:
        self.status = "cancelled"
        self._log("order_cancelled", reason=reason)
        return {"ok": True, "status": "cancelled", "reason": reason}

    # -- structured output for the distributor OMS --------------------------
    def to_order_record(self) -> dict:
        r = self.retailer
        return {
            "order_id": self.order_id,
            "order_datetime_utc": datetime.now(timezone.utc).isoformat(),
            "channel": "AI_TELECALLING",
            "retailer_id": self.retailer_id,
            "retailer_name": r["Retailer_Name"],
            "distributor_id": self.distributor_id,
            "currency": "INR",
            "lines": [l.as_dict() for l in self.lines.values()],
            "order_value_inr": self.order_value_inr(),
            "confirmation_status": "CONFIRMED" if self.status == "confirmed" else self.status.upper(),
            "pricing_basis": "Distributor_Billing_Price_INR",
            "inventory_snapshot_date": self.repo.stock(self.distributor_id, "P001")["as_of"],
            "exceptions": {
                "complaints": self.complaints,
                "callbacks": self.callbacks,
                "escalations": self.escalations,
                "market_insights": self.insights,
                "do_not_call_requested": self.dnc_requested,
            },
            # Demand sensing: what this retailer wanted and could not get.
            # Aggregated across calls this becomes the distributor's reorder
            # list and a quantified revenue leak (see demand_signal.py).
            "unmet_demand": self.lost_demand.summary(),
            "audit_trail": self.events,
        }
