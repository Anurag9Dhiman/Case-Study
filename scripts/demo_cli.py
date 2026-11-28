"""Terminal demo - a backup path if the browser console is unavailable.

    python scripts/demo_cli.py R003
    python scripts/demo_cli.py --list
"""
from __future__ import annotations

import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
load_dotenv(ROOT / ".env")

from marico_agent import business_logic as BL      # noqa: E402
from marico_agent.agent import CallSession          # noqa: E402
from marico_agent.data_layer import load_repo       # noqa: E402

C = {"g": "\033[32m", "y": "\033[33m", "r": "\033[31m", "b": "\033[34m",
     "d": "\033[90m", "B": "\033[1m", "0": "\033[0m"}


def show_tool(name, args, out):
    bad = out.get("ok") is False
    col = C["r"] if bad else C["d"]
    detail = out.get("error") or out.get("status") or out.get("action") or "ok"
    print(f"   {col}{'⛔' if bad else '→'} {name}({args}) ⇒ {detail}{C['0']}")


def main():
    repo = load_repo()
    if "--list" in sys.argv:
        print(f"\n{C['B']}Ranked outbound queue{C['0']}")
        for c in BL.call_list(repo, 12):
            od = f"{c['overdue_days']:+.0f}d" if c["overdue_days"] else "  on cycle"
            print(f"  {c['retailer_id']}  {c['name']:<28} {c['language']:<10} "
                  f"{c['window']}  score {c['score']:.2f}  {od}")
        print(f"\n{C['r']}Blocked by compliance (do-not-call){C['0']}")
        for rid in repo.retailers.Retailer_ID:
            p = BL.call_priority(repo, rid)
            if not p["callable"]:
                print(f"  {rid}  {repo.retailer(rid)['Retailer_Name']}")
        return

    rid = next((a for a in sys.argv[1:] if a.startswith("R")), "R003")
    s = CallSession(rid, repo=repo)
    r = s.retailer
    print(f"\n{C['B']}── Calling {r['Retailer_Name']} ({rid}) · {r['City']} · "
          f"{r['Preferred_Language']} · distributor {r['Distributor_ID']} ──{C['0']}")

    if s.blocked:
        print(f"\n{C['r']}{C['B']}CALL BLOCKED{C['0']}  {s.block_reason}")
        print(f"{C['d']}The compliance gate runs before the model is ever invoked.{C['0']}\n")
        return

    print(f"\n{C['g']}{C['B']}Agent:{C['0']} {s.open_call(on_tool=show_tool)}")
    while not s.ended:
        try:
            line = input(f"\n{C['y']}{C['B']}Retailer:{C['0']} ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line or line in ("quit", "exit"):
            break
        print()
        print(f"{C['g']}{C['B']}Agent:{C['0']} {s.say(line, on_tool=show_tool)}")

    snap = s.snapshot()
    o = snap["order"]
    print(f"\n{C['B']}── Order state ──{C['0']}")
    for l in o["lines"]:
        print(f"   {l['product']:<38} {l['quantity_units']:>4} {l['selling_unit']:<14} "
              f"INR {l['line_value_inr']:>9,.2f}")
    print(f"   {'TOTAL':<38} {'':>4} {'':<14} INR {o['order_value_inr']:>9,.2f}")
    print(f"   status: {o['status']}" + (f"   order_id: {snap['order_id']}" if snap["order_id"] else ""))
    e = snap["exceptions"]
    for k in ("complaints", "callbacks", "escalations", "insights"):
        if e[k]:
            print(f"   {k}: {e[k]}")
    u = snap["usage"]
    print(f"\n{C['d']}   {u['requests']} model requests · {u['input']:,} in "
          f"({u['cache_read']:,} cached) · {u['output']:,} out{C['0']}\n")


if __name__ == "__main__":
    main()
