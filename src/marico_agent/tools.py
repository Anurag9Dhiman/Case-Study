"""Deterministic tool layer exposed to the LLM.

Every commercial fact the agent states must come from one of these calls.
The model orchestrates the conversation; these functions hold the authority.
"""
from __future__ import annotations

from datetime import datetime, timezone

from . import business_logic as BL
from .data_layer import Repo
from .oms import post_order
from .order_state import OrderState

TOOLS = [
    {
        "name": "get_retailer_context",
        "description": (
            "Load the retailer's profile, preferred language, distributor, recent purchase "
            "history and the replenishment basket that is currently due. Call this once at "
            "the start of every call before saying anything substantive."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "resolve_product",
        "description": (
            "Map what the retailer said into exactly one catalogue SKU. ALWAYS use this "
            "instead of guessing a SKU. If it returns status 'ambiguous' you MUST ask the "
            "retailer which pack size they mean before adding anything."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"spoken_text": {"type": "string",
                           "description": "The product phrase the retailer used, e.g. 'Parachute small bottle'."}},
            "required": ["spoken_text"],
        },
    },
    {
        "name": "resolve_quantity",
        "description": (
            "Convert a spoken quantity into sellable units for a specific SKU. Handles "
            "colloquial numbers, litres-to-packs, and detects box/case phrasing and vague "
            "quantities. If it returns 'needs_clarification' you MUST ask the retailer "
            "rather than assume a number."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "spoken_text": {"type": "string", "description": "e.g. '10 boxes', 'pandrah', '10 litre'"},
                "sku_id": {"type": "string"},
            },
            "required": ["spoken_text", "sku_id"],
        },
    },
    {
        "name": "get_product_info",
        "description": (
            "Authoritative commercial facts for ONE SKU: pack size, selling unit, the "
            "retailer's buying rate, consumer MRP, the retailer's margin, minimum order "
            "quantity and live availability. MUST be called before quoting any price, "
            "pack size, margin or rate. Never state these from memory."
        ),
        "input_schema": {"type": "object", "properties": {"sku_id": {"type": "string"}},
                         "required": ["sku_id"]},
    },
    {
        "name": "check_stock",
        "description": "Check live distributor stock for a SKU before offering or promising it.",
        "input_schema": {"type": "object", "properties": {"sku_id": {"type": "string"}},
                         "required": ["sku_id"]},
    },
    {
        "name": "set_order_line",
        "description": (
            "Add a SKU to the order, or REPLACE its quantity if already present. Use this "
            "for quantity changes too - pass the new total, not a delta. Rejects "
            "out-of-stock SKUs and quantities above available stock."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"sku_id": {"type": "string"},
                           "units": {"type": "integer", "description": "Total sellable units for this line."}},
            "required": ["sku_id", "units"],
        },
    },
    {
        "name": "remove_order_line",
        "description": "Remove a SKU from the order entirely.",
        "input_schema": {"type": "object", "properties": {"sku_id": {"type": "string"}},
                         "required": ["sku_id"]},
    },
    {
        "name": "get_cross_sell_suggestion",
        "description": (
            "Get at most ONE relevant, in-stock cross-sell or upsell for this retailer. "
            "Returns offer=false when there is no good opportunity or the distributor "
            "cannot supply it - in that case do not pitch anything."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "summarise_order_for_readback",
        "description": (
            "Get the full current order to read back to the retailer. MUST be called "
            "immediately before confirm_order, and again after any correction."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "confirm_order",
        "description": (
            "Finalise the order and submit it to the distributor OMS. Only call this AFTER "
            "reading the order back and receiving an explicit yes from the retailer."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "cancel_order",
        "description": "Close the call without an order (retailer declined or is not interested).",
        "input_schema": {"type": "object", "properties": {"reason": {"type": "string"}},
                         "required": ["reason"]},
    },
    {
        "name": "schedule_callback",
        "description": "Record a callback request when the retailer is busy or asks to be called later.",
        "input_schema": {
            "type": "object",
            "properties": {"preferred_time": {"type": "string", "description": "As stated, e.g. 'after 5 PM'"},
                           "reason": {"type": "string"}},
            "required": ["preferred_time", "reason"],
        },
    },
    {
        "name": "log_complaint",
        "description": "Record a complaint about a previous order or delivery. Never dismiss one.",
        "input_schema": {
            "type": "object",
            "properties": {"complaint_text": {"type": "string"},
                           "category": {"type": "string",
                                        "enum": ["wrong_quantity", "wrong_sku", "damaged", "late_delivery",
                                                 "pricing", "other"]}},
            "required": ["complaint_text", "category"],
        },
    },
    {
        "name": "request_human_escalation",
        "description": (
            "Hand the conversation to a human sales representative. Use for: explicit "
            "requests for a human, discount or credit negotiations, disputes, anything "
            "outside ordering, or when you are not confident you can handle the query."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"reason": {"type": "string"},
                           "category": {"type": "string",
                                        "enum": ["retailer_requested", "commercial_terms", "complaint_dispute",
                                                 "out_of_scope", "low_confidence"]}},
            "required": ["reason", "category"],
        },
    },
    {
        "name": "record_do_not_call",
        "description": "Record that the retailer asked not to be called again. Always honour this immediately.",
        "input_schema": {"type": "object", "properties": {"reason": {"type": "string"}}, "required": []},
    },
    {
        "name": "log_market_insight",
        "description": "Capture competitor activity or market intelligence mentioned during the call.",
        "input_schema": {"type": "object", "properties": {"insight": {"type": "string"}},
                         "required": ["insight"]},
    },
    {
        "name": "end_call",
        "description": "End the call. Use after the order is confirmed, declined, or escalated.",
        "input_schema": {"type": "object",
                         "properties": {"outcome": {"type": "string",
                                        "enum": ["order_confirmed", "no_order", "callback", "escalated", "dnc"]}},
                         "required": ["outcome"]},
    },
]


class ToolBox:
    """Binds the tool schemas to a live OrderState."""

    def __init__(self, repo: Repo, state: OrderState):
        self.repo = repo
        self.state = state
        self.call_ended: str | None = None
        # Tool faults are surfaced, never swallowed (see dispatch).
        self.faults: list[dict] = []

    # ------------------------------------------------------------------
    def dispatch(self, name: str, args: dict) -> dict:
        fn = getattr(self, f"_t_{name}", None)
        if fn is None:
            return {"ok": False, "error": f"unknown_tool:{name}"}
        try:
            return fn(**args)
        except TypeError as e:
            return {"ok": False, "error": "bad_arguments", "detail": str(e)}
        except Exception as e:  # noqa: BLE001
            # Last line of defence. The model can pass anything; a tool fault
            # must become a refusal the agent can talk about, not an exception
            # that drops the call. Logged for the operator console.
            self.faults.append({"tool": name, "args": args,
                                "error": f"{type(e).__name__}: {e}"})
            return {"ok": False, "error": "tool_fault", "tool": name,
                    "message": ("Something went wrong on our side. Apologise, do not "
                                "invent a result, and offer to call back or escalate.")}

    # ------------------------------------------------------------------
    def _t_get_retailer_context(self) -> dict:
        rid = self.state.retailer_id
        r = self.repo.retailer(rid)
        prio = BL.call_priority(self.repo, rid)
        basket = BL.recommend_basket(self.repo, rid)
        return {
            "retailer_id": rid, "retailer_name": r["Retailer_Name"],
            "city": r["City"], "state": r["State"],
            "preferred_language": r["Preferred_Language"],
            "outlet_type": r["Outlet_Type"], "segment": r["Retailer_Segment"],
            "distributor_id": r["Distributor_ID"],
            "typical_order_value_inr": r.get("Typical_Order_Value_INR"),
            "purchase_frequency_days": r.get("Purchase_Frequency_Days"),
            "call_priority": prio,
            "due_basket": basket,
            "guidance": (
                "Open in the preferred language. Reference the due basket naturally - do not "
                "list every SKU. Quantities below are historical, not commitments."
            ),
        }

    def _t_resolve_product(self, spoken_text: str) -> dict:
        return BL.resolve_sku(self.repo, spoken_text, self.state.retailer_id)

    def _t_resolve_quantity(self, spoken_text: str, sku_id: str) -> dict:
        return BL.resolve_quantity(self.repo, spoken_text, sku_id, self.state.retailer_id)

    def _t_get_product_info(self, sku_id: str) -> dict:
        """Every commercial fact about a SKU, from the book - never from memory.

        Capability 6 of the brief is handling product, pricing and pack-size
        questions. Without this tool the model can only refuse (because the
        system prompt forbids stating a price from memory) or invent one.

        Note which price is which: the retailer BUYS at
        Distributor_Billing_Price_INR. MRP is what the consumer pays, and the
        gap is the retailer's margin - the single most persuasive thing a
        real telecaller says. In this catalogue the percentage is a flat 20%
        on all 20 SKUs, so only the absolute rupee margin differs (INR 4 on a
        sachet to INR 205 on Saffola Gold 5 litre).
        """
        p = self.repo.product(sku_id)
        if p is None:
            return {"ok": False, "error": "unknown_sku", "sku_id": sku_id,
                    "message": "No such SKU. Use resolve_product first."}
        rate = float(p["Distributor_Billing_Price_INR"])
        mrp = float(p["MRP_INR"])
        margin = round(mrp - rate, 2)
        st = self.repo.stock(self.state.distributor_id, sku_id)
        return {
            "ok": True,
            "sku_id": sku_id,
            "label": self.repo.product_label(sku_id),
            "brand": str(p["Brand"]),
            "category": str(p["Category"]),
            "pack_size": str(p["Pack_Size"]),
            "selling_unit": str(p["Selling_Unit"]),
            "min_order_units": int(p["MOQ_Units"]),
            "retailer_rate_inr": rate,
            "consumer_mrp_inr": mrp,
            "retailer_margin_inr_per_unit": margin,
            "retailer_margin_pct": round(margin / mrp * 100, 1) if mrp else None,
            "available_units": st["available_units"],
            "can_sell": st["available_units"] > 0,
            "guidance": (
                f"Quote {rate:.0f} rupees as the retailer's own rate for one "
                f"{p['Selling_Unit']}. MRP {mrp:.0f} is the consumer price - quote it "
                f"only to explain the {margin:.0f} rupees per unit the retailer keeps. "
                f"Never quote MRP as what they pay."
            ),
        }

    def _t_check_stock(self, sku_id: str) -> dict:
        st = self.repo.stock(self.state.distributor_id, sku_id)
        return {"sku_id": sku_id, "label": self.repo.product_label(sku_id),
                "distributor_id": self.state.distributor_id, **st,
                "can_sell": st["available_units"] > 0}

    @staticmethod
    def _coerce_units(units) -> int | None:
        """Model-supplied quantities are untrusted input.

        A hallucination, a mangled transcription or a jailbreak can put NaN,
        infinity, a string, a float or a 2**63 integer here. Found by
        tests/test_properties.py, which crashed the tool layer with
        units=inf on its first generated sequence. A tool must REFUSE bad
        input, never raise - an exception mid-call drops a live retailer.
        """
        if isinstance(units, bool):
            return None
        if isinstance(units, str):
            try:
                units = float(units.strip())
            except (ValueError, AttributeError):
                return None
        if isinstance(units, float):
            if units != units or units in (float("inf"), float("-inf")):
                return None          # NaN / +-inf
            if units != int(units):
                return None          # 2.5 pieces is not a quantity to guess at
            units = int(units)
        if not isinstance(units, int):
            return None
        # Nothing in this catalogue is ordered by the million; a number that
        # large is a fault, not an order.
        if abs(units) > 1_000_000:
            return None
        return units

    def _t_set_order_line(self, sku_id: str, units: int) -> dict:
        n = self._coerce_units(units)
        if n is None:
            return {"ok": False, "error": "invalid_quantity", "received": repr(units),
                    "message": ("That quantity is not a whole number of units. Ask the "
                                "retailer to restate how many they want. Do not guess.")}
        res = self.state.set_line(sku_id, n)
        if not res.get("ok") and res.get("error") in ("out_of_stock", "insufficient_stock"):
            alt = self._alternatives(sku_id)
            if alt:
                res["in_stock_alternatives"] = alt
        return res

    def _alternatives(self, sku_id: str) -> list[dict]:
        """Same-brand or same-category SKUs the distributor can actually ship."""
        p = self.repo.product(sku_id)
        if not p:
            return []
        out = []
        for _, q in self.repo.products.iterrows():
            if q.SKU_ID == sku_id:
                continue
            if q.Brand != p["Brand"] and q.Category != p["Category"]:
                continue
            st = self.repo.stock(self.state.distributor_id, q.SKU_ID)
            if st["available_units"] > 0:
                out.append({"sku_id": q.SKU_ID, "label": f"{q.Product_Name} {q.Pack_Size}",
                            "available_units": st["available_units"],
                            "same_brand": q.Brand == p["Brand"]})
        out.sort(key=lambda x: (not x["same_brand"], -x["available_units"]))
        return out[:3]

    def _t_remove_order_line(self, sku_id: str) -> dict:
        return self.state.remove_line(sku_id)

    def _t_get_cross_sell_suggestion(self) -> dict:
        return BL.cross_sell(self.repo, self.state.retailer_id, list(self.state.lines))

    def _t_summarise_order_for_readback(self) -> dict:
        return self.state.request_confirmation()

    def _t_confirm_order(self) -> dict:
        res = self.state.confirm()
        if res.get("ok"):
            res["oms"] = post_order(self.state.to_order_record())
        return res

    def _t_cancel_order(self, reason: str) -> dict:
        return self.state.cancel(reason)

    def _t_schedule_callback(self, preferred_time: str, reason: str) -> dict:
        rec = {"retailer_id": self.state.retailer_id, "preferred_time": preferred_time,
               "reason": reason, "created_utc": datetime.now(timezone.utc).isoformat(),
               "status": "SCHEDULED"}
        self.state.callbacks.append(rec)
        self.state._log("callback_scheduled", **rec)
        return {"ok": True, "callback": rec,
                "message": "Callback recorded. Do not push for an order now."}

    def _t_log_complaint(self, complaint_text: str, category: str) -> dict:
        rec = {"retailer_id": self.state.retailer_id, "category": category,
               "text": complaint_text, "created_utc": datetime.now(timezone.utc).isoformat(),
               "status": "OPEN", "routed_to": "distributor_service_desk"}
        self.state.complaints.append(rec)
        self.state._log("complaint_logged", category=category)
        return {"ok": True, "complaint": rec, "ticket_id": f"CMP-{len(self.state.complaints):04d}",
                "message": "Complaint logged and routed. Acknowledge it sincerely and do not "
                           "promise a specific resolution or credit."}

    def _t_request_human_escalation(self, reason: str, category: str) -> dict:
        rec = {"retailer_id": self.state.retailer_id, "category": category, "reason": reason,
               "created_utc": datetime.now(timezone.utc).isoformat(), "status": "QUEUED"}
        self.state.escalations.append(rec)
        self.state._log("escalated", category=category)
        return {"ok": True, "escalation": rec, "message": "A human sales representative will "
                "be assigned. Tell the retailer someone will call back, and do not obstruct."}

    def _t_record_do_not_call(self, reason: str = "") -> dict:
        self.state.dnc_requested = True
        self.state._log("dnc_recorded", reason=reason)
        return {"ok": True, "message": "Do-not-call preference recorded. Apologise briefly, "
                "confirm they will not be called again, and close politely."}

    def _t_log_market_insight(self, insight: str) -> dict:
        rec = {"retailer_id": self.state.retailer_id, "insight": insight,
               "created_utc": datetime.now(timezone.utc).isoformat()}
        self.state.insights.append(rec)
        self.state._log("insight_logged")
        return {"ok": True, "message": "Insight captured for the sales team."}

    def _t_end_call(self, outcome: str) -> dict:
        self.call_ended = outcome
        self.state._log("call_ended", outcome=outcome)
        return {"ok": True, "outcome": outcome}
