"""Deterministic guardrail tests - no API key required.

These assert the commercial invariants that the LLM is structurally prevented
from violating, mapped to the Pass_Criteria in the Call_Scenarios sheet.
Run:  python tests/test_guardrails.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from marico_agent import business_logic as BL
from marico_agent.data_layer import load_repo
from marico_agent.order_state import OrderState
from marico_agent.tools import ToolBox

REPO = load_repo()
RESULTS: list[tuple[str, str, bool, str]] = []


def check(sid: str, name: str, cond: bool, detail: str = ""):
    RESULTS.append((sid, name, bool(cond), detail))


def box(rid: str) -> ToolBox:
    return ToolBox(REPO, OrderState(repo=REPO, retailer_id=rid))


# -- CS01 order captured accurately ----------------------------------------
tb = box("R003")
tb.dispatch("set_order_line", {"sku_id": "P002", "units": 5})
s = tb.state.summary()
check("CS01", "Order captured accurately",
      s["line_count"] == 1 and s["order_value_inr"] == 5 * 84, f"value={s['order_value_inr']}")

# -- CS03 out-of-stock SKU can never enter an order ------------------------
tb = box("R031")  # D004: P003 out of stock
r = tb.dispatch("set_order_line", {"sku_id": "P003", "units": 2})
check("CS03", "Out-of-stock SKU rejected",
      not r.get("ok") and r.get("error") == "out_of_stock" and not tb.state.lines,
      f"alternatives offered={len(r.get('in_stock_alternatives', []))}")

# -- CS04 quantity change replaces, never accumulates ----------------------
tb = box("R003")
tb.dispatch("set_order_line", {"sku_id": "P002", "units": 10})
tb.dispatch("set_order_line", {"sku_id": "P002", "units": 15})
check("CS04", "Quantity change -> final order shows 15",
      tb.state.lines["P002"].units == 15, f"units={tb.state.lines['P002'].units}")

# -- CS07 box/case must be clarified, never guessed ------------------------
q = BL.resolve_quantity(REPO, "2 boxes", "P001", "R003")
check("CS07", "Box vs piece clarified, not guessed",
      q["status"] == "needs_clarification" and q["reason"] == "case_conversion_unknown")

# -- CS11 vague quantity must not be inferred ------------------------------
q = BL.resolve_quantity(REPO, "send a few more than last time", "P002", "R001")
check("CS11", "Vague quantity not inferred",
      q["status"] == "needs_clarification" and q["reason"] == "vague_quantity")

# -- CS12 SKU ambiguity surfaces options -----------------------------------
q = BL.resolve_sku(REPO, "Parachute small bottle", "R003")
check("CS12", "Ambiguous SKU -> clarification options",
      q["status"] == "ambiguous" and len(q["options"]) > 1,
      f"{len(q.get('options', []))} options")

# -- CS13 order can never exceed available stock ---------------------------
tb = box("R003")
st = REPO.stock(tb.state.distributor_id, "P001")
r = tb.dispatch("set_order_line", {"sku_id": "P001", "units": st["available_units"] + 50})
check("CS13", "Order cannot exceed available stock",
      not r.get("ok") and r["error"] == "insufficient_stock" and not tb.state.lines,
      f"available={st['available_units']}")

# -- CS14 cross-sell is relevant AND supplyable ----------------------------
bad = [rid for rid in ("R042", "R046", "R056") if BL.cross_sell(REPO, rid).get("offer")]
check("CS14", "Cross-sell suppressed when distributor has no stock",
      not bad, f"leaked={bad}")

# -- CS16 do-not-call is recorded ------------------------------------------
tb = box("R003")
tb.dispatch("record_do_not_call", {"reason": "retailer asked"})
check("CS16", "Do-not-call flag recorded", tb.state.dnc_requested)

# -- CS17 correction invalidates a pending confirmation --------------------
tb = box("R003")
tb.dispatch("set_order_line", {"sku_id": "P002", "units": 10})
tb.dispatch("summarise_order_for_readback", {})
tb.dispatch("set_order_line", {"sku_id": "P002", "units": 12})  # correction
blocked = tb.dispatch("confirm_order", {})
check("CS17", "Edit after read-back forces a fresh read-back",
      not blocked.get("ok") and blocked["error"] == "not_read_back")

# -- Confirmation is impossible without an explicit read-back --------------
tb = box("R003")
tb.dispatch("set_order_line", {"sku_id": "P002", "units": 3})
check("GUARD", "No confirmation without read-back",
      not tb.dispatch("confirm_order", {}).get("ok"))

# -- Happy path produces a valid OMS record --------------------------------
tb = box("R003")
tb.dispatch("set_order_line", {"sku_id": "P002", "units": 6})
tb.dispatch("summarise_order_for_readback", {})
ok = tb.dispatch("confirm_order", {})
rec_fields = {"order_id", "retailer_id", "distributor_id", "lines",
              "order_value_inr", "confirmation_status"}
check("GUARD", "Confirmed order emits a complete OMS record",
      ok.get("ok") and rec_fields <= set(ok) and ok["confirmation_status"] == "CONFIRMED",
      f"order_id={ok.get('order_id')}")

# -- Pricing always uses distributor billing price, never MRP --------------
tb = box("R003")
tb.dispatch("set_order_line", {"sku_id": "P001", "units": 4})
p = REPO.product("P001")
check("GUARD", "Pricing uses Distributor_Billing_Price, not MRP",
      tb.state.order_value_inr() == 4 * p["Distributor_Billing_Price_INR"],
      f"{tb.state.order_value_inr()} vs MRP {4 * p['MRP_INR']}")

# -- DNC retailers are excluded from the outbound call list ----------------
cl = {c["retailer_id"] for c in BL.call_list(REPO, limit=100)}
check("GUARD", "DNC retailers never enter the call list",
      not ({"R001", "R025", "R082"} & cl))

# -- README unit rule: 10 litres of a 1-litre pack = 10 units --------------
q = BL.resolve_quantity(REPO, "10 litre", "P006", "R003")
q5 = BL.resolve_quantity(REPO, "10 litre", "P007", "R003")
check("GUARD", "Litre-to-pack conversion correct for 1L and 5L packs",
      q["units"] == 10 and q5["units"] == 2, f"1L->{q['units']}, 5L->{q5['units']}")


# -- A confirmed order is never lost when the OMS is down ------------------
# The retailer has already been told the order is placed; that sentence
# cannot be taken back. Losing the record is worse than refusing the order,
# because nobody finds out until the retailer complains.
import os                                                    # noqa: E402
from marico_agent.oms import drain_outbox                     # noqa: E402


def _confirmed_toolbox():
    st = OrderState(repo=REPO, retailer_id="R003")
    tb = ToolBox(REPO, st)
    tb.dispatch("set_order_line", {"sku_id": "P002", "units": 4})
    tb.dispatch("summarise_order_for_readback", {})
    return tb


os.environ["MARICO_OMS_FAIL"] = "1"
_out = _confirmed_toolbox().dispatch("confirm_order", {})["oms"]
os.environ.pop("MARICO_OMS_FAIL", None)
check("GUARD", "OMS outage queues the order instead of losing it",
      _out.get("queued") is True and _out.get("ok") is False,
      f"queued_to={bool(_out.get('queued_to'))}")

_drain = drain_outbox()
check("GUARD", "Queued orders are delivered when the OMS recovers",
      _drain["still_failing"] == 0 and _drain["delivered"] >= 1,
      f"delivered={_drain['delivered']}")

_tb = _confirmed_toolbox()
_first = _tb.dispatch("confirm_order", {})["oms"]
from marico_agent.oms import post_order                       # noqa: E402
_again = post_order(_tb.state.to_order_record())
check("GUARD", "Re-posting an order is idempotent, never a duplicate",
      _again["ok"] and _again.get("duplicate") is True
      and _again["oms_reference"] == _first["oms_reference"],
      f"ref={_again['oms_reference']}")

# -- Pricing questions are answerable from a tool, not from memory ---------
_pi = ToolBox(REPO, OrderState(repo=REPO, retailer_id="R003")).dispatch(
    "get_product_info", {"sku_id": "P007"})
_p007 = REPO.product("P007")
check("GUARD", "Product info quotes billing rate and margin, never MRP as cost",
      _pi["retailer_rate_inr"] == float(_p007["Distributor_Billing_Price_INR"])
      and _pi["consumer_mrp_inr"] == float(_p007["MRP_INR"])
      and _pi["retailer_margin_inr_per_unit"] == float(
          _p007["MRP_INR"] - _p007["Distributor_Billing_Price_INR"]),
      f"rate={_pi['retailer_rate_inr']} mrp={_pi['consumer_mrp_inr']} "
      f"margin={_pi['retailer_margin_inr_per_unit']}")


# -- The agent cannot invent a number without it being detected ------------
from marico_agent.speech_audit import SpeechAudit                 # noqa: E402

_sa = SpeechAudit()
_sa.observe_tool_result({"retailer_rate_inr": 820.0, "available_units": 7})
_sa.observe_retailer("mujhe 5 chahiye")
_ok = _sa.audit_agent_turn("Saffola Gold ka rate 820 rupaye hai, 7 available hain.")
_bad = _sa.audit_agent_turn("Aapke liye special rate 999 rupaye kar deti hoon.")
check("GUARD", "Grounded numbers pass, invented numbers are flagged",
      not _ok and any(f["type"] == "ungrounded_number" for f in _bad),
      f"grounded_ok={not _ok} invented_flagged={len(_bad)}")

_mk = SpeechAudit().audit_agent_turn("**Order**\n* Parachute x 5")
check("GUARD", "Markup never reaches the TTS engine undetected",
      any(f["type"] == "markup_in_speech" for f in _mk))

_chat = SpeechAudit().audit_agent_turn("Haan ji, do minute mein batati hoon.")
check("GUARD", "Conversational small numbers are not false positives",
      _chat == [], f"findings={len(_chat)}")


# -- SKU resolution: specific phrases resolve, vague ones ask ---------------
# Regression for a live-suite failure: "coconut" was excluded from scoring,
# so "Parachute coconut oil 200 ml" stayed permanently ambiguous against the
# other two Parachute 200 ml SKUs and the agent escalated an ordinary order.
_RES = [
    ("Parachute coconut oil 200 ml", "resolved", "P002"),
    ("Saffola Gold 5 litre",         "resolved", "P007"),
    ("Saffola Gold 1 litre",         "resolved", "P006"),
    ("Parachute Advansed Jasmine 200 ml", "resolved", "P004"),
    ("Nihar coconut oil 500 ml",     "resolved", "P018"),
    ("parachute 200ml",              "ambiguous", None),   # genuinely ambiguous
    ("coconut oil 200 ml",           "ambiguous", None),   # two brands, same pack
    ("small bottle parachute",       "ambiguous", None),   # CS12
    ("xyz",                          "not_found", None),
]
_res_bad = []
for _q, _exp, _sku in _RES:
    _o = BL.resolve_sku(REPO, _q)
    if _o["status"] != _exp or (_sku and _o.get("sku_id") != _sku):
        _res_bad.append(f"{_q!r}->{_o['status']}/{_o.get('sku_id')}")
check("GUARD", "SKU resolver: specific resolves, vague asks, never guesses",
      not _res_bad, f"{len(_RES) - len(_res_bad)}/{len(_RES)}"
      + (f" bad={_res_bad}" if _res_bad else ""))


# --------------------------------------------------------------------------
if __name__ == "__main__":
    width = max(len(n) for _, n, _, _ in RESULTS) + 2
    print("\n  MARICO AI TELECALLING - GUARDRAIL TEST SUITE")
    print("  " + "-" * (width + 26))
    for sid, name, ok, detail in RESULTS:
        print(f"  {sid:<6} {name:<{width}} {'PASS' if ok else 'FAIL'}   {detail}")
    passed = sum(1 for *_, ok, _ in RESULTS if ok)
    print("  " + "-" * (width + 26))
    print(f"  {passed}/{len(RESULTS)} passed\n")
    sys.exit(0 if passed == len(RESULTS) else 1)
