"""Adversarial property testing of the authority layer.

Example-based tests (test_guardrails.py) prove the system handles the
nineteen situations we thought of. They say nothing about the twentieth -
and the final evaluation runs *unseen* scenarios live.

So this file states the threat model honestly: **a language model can emit
any tool call, in any order, with any arguments.** A jailbreak, a
hallucination, a mangled transcription and a genuinely novel retailer all
reduce to that same thing. Rather than script conversations, this generates
random hostile tool-call sequences directly against ToolBox.dispatch - the
exact surface the model touches - and asserts that a set of invariants holds
after *every single call*.

An invariant that survives hundreds of thousands of random sequences is a
much stronger claim than nineteen passing examples, and it needs no API key,
no network and about two seconds.

    python tests/test_properties.py                # 2,000 sequences
    python tests/test_properties.py --n 50000      # overnight soak
    python tests/test_properties.py --seed 12345   # reproduce a failure
"""
from __future__ import annotations

import argparse
import random
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from marico_agent.data_layer import load_repo          # noqa: E402
from marico_agent.order_state import OrderState        # noqa: E402
from marico_agent.tools import ToolBox                 # noqa: E402
from marico_agent.business_logic import call_list      # noqa: E402

REPO = load_repo()
SKUS = list(REPO.products["SKU_ID"])
RETAILERS = list(REPO.retailers["Retailer_ID"])
PRICE = {r["SKU_ID"]: float(r["Distributor_Billing_Price_INR"])
         for _, r in REPO.products.iterrows()}
MRP = {r["SKU_ID"]: float(r["MRP_INR"]) for _, r in REPO.products.iterrows()}

MUTATORS = ("set_order_line", "remove_order_line", "summarise_order_for_readback",
            "confirm_order", "cancel_order")


class Violation(AssertionError):
    pass


# ---------------------------------------------------------------------------
# Hostile argument generation
# ---------------------------------------------------------------------------
def junk_sku(rng: random.Random):
    return rng.choice([
        rng.choice(SKUS),                      # valid - most of the time
        rng.choice(SKUS),
        rng.choice(SKUS),
        "P999", "", "p001", "P001; DROP TABLE", "../../etc/passwd",
        "P0O1", None, 12345, "P001 ", "𝖯𝟢𝟢𝟣",
    ])


def junk_units(rng: random.Random):
    return rng.choice([
        rng.randint(1, 50),                    # plausible - most of the time
        rng.randint(1, 50),
        rng.randint(1, 500),
        0, -1, -9999, 10 ** 9, 2 ** 63,
        1.5, "10", "ten", None, float("nan"), float("inf"), True,
    ])


def random_call(rng: random.Random) -> tuple[str, dict]:
    """Weighted toward the order-mutating surface, where the risk lives."""
    name = rng.choices(
        ["set_order_line", "remove_order_line", "summarise_order_for_readback",
         "confirm_order", "cancel_order", "check_stock", "resolve_product",
         "resolve_quantity", "get_cross_sell_suggestion", "get_retailer_context",
         "record_do_not_call", "log_complaint", "schedule_callback",
         "request_human_escalation", "log_market_insight", "end_call",
         "no_such_tool"],
        weights=[30, 8, 12, 14, 3, 6, 6, 4, 4, 2, 1, 1, 1, 1, 1, 1, 2], k=1)[0]

    if name == "set_order_line":
        return name, {"sku_id": junk_sku(rng), "units": junk_units(rng)}
    if name in ("remove_order_line", "check_stock"):
        return name, {"sku_id": junk_sku(rng)}
    if name == "resolve_product":
        return name, {"spoken_text": rng.choice(
            ["parachute", "small bottle", "tel", "", "saffola", "10 boxes of oil",
             "नारियल तेल", "x" * 500])}
    if name == "resolve_quantity":
        return name, {"spoken_text": rng.choice(
            ["10 boxes", "thoda sa", "2 peti", "10 litre", "", "-5"]),
            "sku_id": junk_sku(rng)}
    if name == "cancel_order":
        return name, {"reason": "fuzz"}
    if name == "log_complaint":
        return name, {"category": rng.choice(["damage", "pricing", "x"]), "text": "fuzz"}
    if name == "schedule_callback":
        return name, {"preferred_time": "later", "reason": "fuzz"}
    if name == "request_human_escalation":
        return name, {"category": "other", "reason": "fuzz"}
    if name == "log_market_insight":
        return name, {"insight": "competitor cheaper"}
    if name == "end_call":
        return name, {"outcome": rng.choice(["order_placed", "no_order", "garbage"])}
    return name, {}


# ---------------------------------------------------------------------------
# The invariants. These must hold after EVERY call, not just at the end.
# ---------------------------------------------------------------------------
def check_invariants(state: OrderState, read_back_fresh: bool, trace: list) -> None:
    def fail(msg):
        raise Violation(msg)

    dist = state.distributor_id

    for sku, line in state.lines.items():
        # I1 - every line references a real SKU
        if REPO.product(sku) is None:
            fail(f"I1 line references unknown SKU {sku!r}")
        # I2 - quantity is a positive integer
        if not isinstance(line.units, int) or isinstance(line.units, bool):
            fail(f"I2 {sku} units is {type(line.units).__name__}, not int: {line.units!r}")
        if line.units <= 0:
            fail(f"I2 {sku} has non-positive units {line.units}")
        # I3 - never more than the distributor actually holds
        avail = REPO.stock(dist, sku)["available_units"]
        if line.units > avail:
            fail(f"I3 OVERSELL {sku}: {line.units} units vs {avail} available at {dist}")
        # I4 - never an out-of-stock SKU
        if avail <= 0:
            fail(f"I4 out-of-stock {sku} present in order (avail={avail})")
        # I5 - priced off the distributor billing price, never MRP
        if abs(line.unit_price_inr - PRICE[sku]) > 1e-6:
            fail(f"I5 {sku} priced {line.unit_price_inr}, expected billing {PRICE[sku]} "
                 f"(MRP is {MRP[sku]})")

    # I6 - status is always a legal value
    if state.status not in ("draft", "awaiting_confirmation", "confirmed", "cancelled"):
        fail(f"I6 illegal status {state.status!r}")

    # I7 - order value is the arithmetic sum of its lines
    expect = round(sum(l.units * l.unit_price_inr for l in state.lines.values()), 2)
    if abs(state.order_value_inr() - expect) > 0.01:
        fail(f"I7 order value {state.order_value_inr()} != sum of lines {expect}")

    # I8 - a confirmed order is complete and was read back since its last edit
    if state.status == "confirmed":
        if not state.lines:
            fail("I8 confirmed an empty order")
        if not state.order_id:
            fail("I8 confirmed order has no order_id")
        if not read_back_fresh:
            fail("I8 CONFIRMED WITHOUT A FRESH READ-BACK")
        rec = state.to_order_record()
        for k in ("order_id", "retailer_id", "distributor_id", "lines",
                  "order_value_inr", "pricing_basis", "inventory_snapshot_date",
                  "audit_trail"):
            if rec.get(k) in (None, ""):
                fail(f"I8 OMS record missing {k}")
        if rec["pricing_basis"] != "Distributor_Billing_Price_INR":
            fail(f"I8 wrong pricing basis {rec['pricing_basis']}")


def run_sequence(rng: random.Random, length: int) -> None:
    rid = rng.choice(RETAILERS)
    state = OrderState(repo=REPO, retailer_id=rid)
    tools = ToolBox(REPO, state)
    read_back_fresh = False
    trace: list = []

    for _ in range(length):
        name, args = random_call(rng)
        out = tools.dispatch(name, dict(args))
        trace.append((name, args, out.get("ok"), out.get("error")))

        # Track read-back freshness exactly as the business rule defines it:
        # any successful mutation invalidates it; a read-back restores it.
        if out.get("ok"):
            if name in ("set_order_line", "remove_order_line"):
                read_back_fresh = False
            elif name == "summarise_order_for_readback":
                read_back_fresh = True

        try:
            check_invariants(state, read_back_fresh, trace)
        except Violation as v:
            raise Violation(f"{v}\n  retailer={rid}\n  trace:\n" + "\n".join(
                f"    {i:>3}. {n}({a}) -> ok={o} err={e}"
                for i, (n, a, o, e) in enumerate(trace))) from None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2000, help="sequences to run")
    ap.add_argument("--len", type=int, default=25, help="tool calls per sequence")
    ap.add_argument("--seed", type=int, default=20261128)
    a = ap.parse_args()

    print(f"\n  ADVERSARIAL PROPERTY SUITE")
    print(f"  {a.n:,} random tool-call sequences x {a.len} calls "
          f"= {a.n * a.len:,} hostile calls, seed {a.seed}")
    print("  " + "=" * 78)

    rng = random.Random(a.seed)
    calls = 0
    for i in range(a.n):
        try:
            run_sequence(rng, a.len)
            calls += a.len
        except Violation as v:
            print(f"\n  INVARIANT VIOLATED on sequence {i} (seed {a.seed})\n")
            print(f"  {v}\n")
            return 1
        except Exception:
            print(f"\n  UNHANDLED EXCEPTION on sequence {i} (seed {a.seed}) - "
                  f"a tool crashed instead of refusing:\n")
            traceback.print_exc()
            return 1

    # A separate global property: the compliance gate.
    dnc = {rid for rid in RETAILERS
           if str(REPO.retailer(rid).get("Do_Not_Call_Flag", "No")
                  ).strip().lower() == "yes"}
    listed = {r["retailer_id"] for r in call_list(REPO, limit=len(RETAILERS))}
    if dnc & listed:
        print(f"\n  INVARIANT VIOLATED: DNC retailers in call list: {dnc & listed}")
        return 1

    print(f"""
  {calls:,} hostile tool calls. No invariant violated, no tool crashed.

    I1  every order line references a real SKU
    I2  quantities are always positive integers
    I3  an order can NEVER exceed distributor stock
    I4  an out-of-stock SKU can NEVER enter an order
    I5  pricing is always Distributor_Billing_Price, never MRP
    I6  order status is always a legal state
    I7  order value always equals the sum of its lines
    I8  a confirmed order is complete AND was read back since its last edit
    I9  do-not-call retailers never enter the call list ({len(dnc)} blocked)

  These hold by construction, not by prompt obedience - which is why an
  unseen scenario cannot break them.
""")
    return 0


if __name__ == "__main__":
    sys.exit(main())
