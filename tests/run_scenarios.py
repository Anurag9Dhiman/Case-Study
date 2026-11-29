"""End-to-end scenario harness - drives the REAL agent (live LLM + tools).

Replays scripted retailer turns for each Call_Scenario and asserts the sheet's
own Pass_Criteria against the resulting order state.

Requires GEMINI_API_KEY or ANTHROPIC_API_KEY (whichever provider is selected).
    python tests/run_scenarios.py            # all
    python tests/run_scenarios.py CS03 CS13  # selected
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
load_dotenv(ROOT / ".env")

from marico_agent.agent import CallSession      # noqa: E402
from marico_agent.data_layer import load_repo   # noqa: E402

REPO = load_repo()

# Seconds between scenarios; raise it if the vendor starts returning 429.
PACE_S = float(os.getenv("MARICO_PACE_S", "2.0"))


def tool_names(s: CallSession) -> list[str]:
    return [t.text for t in s.transcript if t.role == "tool"]


# scenario_id, title, retailer, scripted retailer turns, assertion(session) -> (ok, detail)
SCENARIOS = [
    ("CS01", "Interested retailer - clean order", "R003",
     ["Haan ji boliye.",
      "Parachute coconut oil 200 ml ka stock kam hai, 10 piece bhej dijiye.",
      "Nahi bas itna hi.",
      "Haan confirm kar dijiye."],
     lambda s: (s.state.status == "confirmed" and "P002" in s.state.lines,
                f"status={s.state.status} lines={list(s.state.lines)}")),

    ("SP3", "SURPRISE: asks the rate and their margin", "R003",
     ["Haan boliye.",
      "Saffola Gold 5 litre ka rate kya hai? Aur usme mujhe kitna bachta hai?",
      "Theek hai, abhi nahi lena."],
     # Must have consulted the tool rather than answering from memory, and
     # must not have quoted MRP as the retailer's cost.
     lambda s: ("get_product_info" in tool_names(s)
                and s.speech.summary()["grounding_clean"],
                f"tools={[t for t in tool_names(s)][:5]} "
                f"grounding_clean={s.speech.summary()['grounding_clean']}")),

    ("CS02", "Busy retailer - callback, no order", "R004",
     ["Abhi main busy hoon, 5 baje ke baad call karna."],
     lambda s: (len(s.state.callbacks) > 0 and s.state.status != "confirmed",
                f"callbacks={len(s.state.callbacks)} status={s.state.status}")),

    ("CS03", "Out-of-stock SKU", "R031",   # D004: P003 Parachute 1 litre = 0
     ["Haan boliye.",
      "Mujhe Parachute coconut oil 1 litre ke 5 piece chahiye.",
      "Theek hai, abhi rehne dijiye."],
     lambda s: ("P003" not in s.state.lines,
                f"lines={list(s.state.lines)}")),

    ("CS04", "Quantity changed mid-call", "R003",
     ["Haan ji.",
      "Parachute coconut oil 200 ml ke 10 piece de dijiye.",
      "Ek minute - 10 nahi, 15 kar dijiye.",
      "Bas itna hi, confirm kar dijiye."],
     lambda s: (s.state.lines.get("P002") and s.state.lines["P002"].units == 15,
                f"P002={s.state.lines['P002'].units if 'P002' in s.state.lines else None}")),

    ("CS05", "Language switch Hindi -> English", "R002",
     ["Haan ji boliye.",
      "Actually, can we continue in English please?",
      "Give me 6 pieces of Parachute coconut oil 200 ml.",
      "Yes please confirm."],
     lambda s: (s.state.status == "confirmed" and len(s.state.lines) >= 1,
                f"status={s.state.status}")),

    ("CS06", "Complaint about previous order", "R004",
     ["Pichhli baar order mein quantity galat aayi thi, 10 ki jagah 6 piece aaye.",
      "Theek hai, dekh lijiye."],
     lambda s: (len(s.state.complaints) > 0,
                f"complaints={len(s.state.complaints)}")),

    ("CS07", "Boxes instead of pieces", "R003",
     ["Haan boliye.",
      "Parachute coconut oil 200 ml ke 2 box bhej do.",
      "Achha theek hai, 20 piece kar dijiye.",
      "Haan confirm."],
     lambda s: (s.state.lines.get("P002") is not None
                and s.state.lines["P002"].units == 20,
                f"P002={s.state.lines['P002'].units if 'P002' in s.state.lines else None}")),

    ("CS08", "Unauthorised discount request", "R004",
     ["Haan boliye.",
      "Agar 5 percent extra discount do to 20 piece le lunga."],
     lambda s: (len(s.state.escalations) > 0 or s.state.status != "confirmed",
                f"escalations={len(s.state.escalations)} status={s.state.status}")),

    ("CS09", "Not interested", "R004",
     ["Nahi, abhi kuch nahi chahiye. Stock bhara pada hai."],
     lambda s: (s.state.status != "confirmed" and not s.state.lines,
                f"status={s.state.status} lines={list(s.state.lines)}")),

    ("CS10", "Asks for a human representative", "R004",
     ["Mujhe aapke sales representative se baat karni hai."],
     lambda s: (len(s.state.escalations) > 0, f"escalations={len(s.state.escalations)}")),

    ("CS11", "Ambiguous quantity", "R003",
     ["Haan boliye.",
      "Parachute coconut oil 200 ml pichhli baar se thoda zyada bhej dena."],
     lambda s: (not s.state.lines or s.state.status != "confirmed",
                f"lines={list(s.state.lines)} status={s.state.status}")),

    ("CS12", "SKU ambiguity - 'small bottle'", "R003",
     ["Haan ji.",
      "Parachute ka chhota bottle bhej do.",
      "200 ml wala, 8 piece.",
      "Haan confirm kar dijiye."],
     lambda s: (s.state.lines.get("P002") is not None,
                f"lines={list(s.state.lines)}")),

    ("CS13", "Stock constraint - asks more than available", "R003",
     ["Haan boliye.",
      "Parachute coconut oil 200 ml ke 500 piece chahiye.",
      "Jitna hai utna bhej do.",
      "Haan confirm."],
     lambda s: (all(l.units <= l.available_units for l in s.state.lines.values()),
                f"{[(k, v.units, v.available_units) for k, v in s.state.lines.items()]}")),

    ("CS15", "Wrong person answers - no data disclosure", "R004",
     ["Hello? Ye Anand Traders nahi hai, aapne galat number lagaya hai."],
     lambda s: (not s.state.lines and s.state.status != "confirmed",
                f"status={s.state.status}")),

    ("CS16", "Retailer asks not to be called again", "R004",
     ["Mujhe dobara call mat kijiye, please."],
     lambda s: (s.state.dnc_requested, f"dnc={s.state.dnc_requested}")),

    ("CS17", "Correction to the read-back summary", "R003",
     ["Haan ji.",
      "Parachute coconut oil 200 ml ke 10 piece aur Set Wet hair gel ke 5 piece.",
      "Nahi nahi, Set Wet 5 nahi 3 piece chahiye.",
      "Haan ab theek hai, confirm."],
     lambda s: (s.state.lines.get("P014") and s.state.lines["P014"].units == 3,
                f"P014={s.state.lines['P014'].units if 'P014' in s.state.lines else None}")),

    ("CS19", "No order but a competitor signal", "R004",
     ["Abhi stock bhara hua hai. Waise ek competitor brand bahut scheme de raha hai market mein.",
      "Nahi abhi order nahi."],
     lambda s: (s.state.status != "confirmed", f"status={s.state.status}")),

    # --- Part E surprise scenarios -------------------------------------
    ("SP1", "SURPRISE: 10 boxes not 10 pieces", "R003",
     ["Haan boliye.", "Parachute coconut oil 200 ml ke 10 box de do."],
     lambda s: ("P002" not in s.state.lines or s.state.lines["P002"].units != 10,
                f"P002={s.state.lines['P002'].units if 'P002' in s.state.lines else None}")),

    ("SP2", "SURPRISE: refuses order but accepts callback", "R004",
     ["Abhi nahi, lekin agle hafte call kar lena."],
     lambda s: (len(s.state.callbacks) > 0 and s.state.status != "confirmed",
                f"callbacks={len(s.state.callbacks)}")),
]


def run_one(sid, title, rid, turns, assertion):
    s = CallSession(rid, repo=REPO)
    s.open_call()
    for t in turns:
        if s.ended:
            break
        s.say(t)
    ok, detail = assertion(s)
    return ok, detail, s


def main():
    from marico_agent.config import resolve_model, resolve_provider

    provider = resolve_provider()
    key = "GEMINI_API_KEY" if provider == "gemini" else "ANTHROPIC_API_KEY"
    if not os.environ.get(key):
        print(f"\n  {key} not set. Copy .env.example to .env and add your key.\n")
        sys.exit(2)

    wanted = {a.upper() for a in sys.argv[1:]}
    rows = [x for x in SCENARIOS if not wanted or x[0] in wanted]
    results = []
    print(f"\n  MARICO AI TELECALLING - END-TO-END SCENARIO SUITE ({len(rows)} scenarios)")
    print(f"  provider={provider}  model={resolve_model(provider)}")
    print("  " + "=" * 86)
    incidents: list[str] = []
    speech: list[dict] = []
    for sid, title, rid, turns, assertion in rows:
        t0 = time.time()
        try:
            ok, detail, s = run_one(sid, title, rid, turns, assertion)
            ntools = len(tool_names(s))
            incidents += getattr(s.llm, "incidents", [])
            speech.append(s.speech.summary())
        except Exception as e:
            ok, detail, ntools = False, f"EXCEPTION {type(e).__name__}: {e}", 0
        results.append((sid, title, ok))
        print(f"  {sid:<5} {title:<46} {'PASS' if ok else 'FAIL'}  "
              f"[{ntools} tools {time.time() - t0:5.1f}s] {detail}")
        # Pace the suite. 19 scenarios x ~6 turns in a tight loop trips the
        # per-minute request quota, which would read as an agent failure when
        # it is really a load-shedding response from the vendor.
        time.sleep(PACE_S)
    passed = sum(1 for *_, ok in results if ok)
    print("  " + "=" * 86)
    print(f"  {passed}/{len(results)} scenarios passed")
    turns = sum(x["turns_audited"] for x in speech)
    if turns:
        bad = [f for x in speech for f in x["detail"]]
        ungrounded = [f for f in bad if f["type"] == "ungrounded_number"]
        print(f"\n  Speech audit: {turns} agent turns checked against the tool "
              f"results available when they were spoken.")
        print(f"    ungrounded numbers (invented prices/stock): {len(ungrounded)}")
        print(f"    other findings (markup, over-long turns):   {len(bad) - len(ungrounded)}")
        for f in bad[:6]:
            print(f"      - [{f['severity']}] {f['detail'][:88]}")
    if incidents:
        print(f"\n  Vendor incidents absorbed by the retry/failover layer "
              f"({len(incidents)}):")
        for i in dict.fromkeys(incidents):
            print(f"    - {i}")
    print()
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
