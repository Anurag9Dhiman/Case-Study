"""Turn-latency benchmark across LLM providers.

    python scripts/latency_bench.py                  # all configured providers
    python scripts/latency_bench.py groq gemini      # selected
    python scripts/latency_bench.py --turns 5

On a phone call, latency is not a nice-to-have, it is the product. A retailer
who waits three seconds assumes the line is dead and starts talking over the
agent; turn-taking collapses and the call is lost regardless of how good the
business logic underneath is.

This measures the full agent turn - model call, tool dispatch, and any
follow-up model calls the tool results trigger - not just the raw model
round-trip, because that is what the retailer actually experiences.
"""
from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from marico_agent.agent import CallSession          # noqa: E402
from marico_agent.config import resolve_model       # noqa: E402

SCRIPT = [
    "Haan boliye.",
    "Parachute 200ml ke 10 piece bhej do.",
    "Saffola Gold 5 litre ka rate kya hai?",
    "Theek hai, bas itna.",
]


def bench(provider: str, turns: int) -> dict:
    s = CallSession("R003", provider=provider)
    lat: list[float] = []
    t0 = time.time()
    s.open_call()
    lat.append(time.time() - t0)
    for utt in SCRIPT[:turns - 1]:
        if s.ended:
            break
        t0 = time.time()
        s.say(utt)
        lat.append(time.time() - t0)
    a = s.speech.summary()
    return {
        "provider": provider, "model": s.model,
        "turns": len(lat), "mean": statistics.mean(lat),
        "p50": statistics.median(lat), "max": max(lat),
        "requests": s.usage.get("requests", 0),
        "grounding_clean": a["grounding_clean"],
        "incidents": len(getattr(s.llm, "incidents", [])),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("providers", nargs="*", default=None)
    ap.add_argument("--turns", type=int, default=5)
    a = ap.parse_args()
    import os
    wanted = a.providers or [p for p, k in
                             (("groq", "GROQ_API_KEY"), ("gemini", "GEMINI_API_KEY"),
                              ("anthropic", "ANTHROPIC_API_KEY")) if os.getenv(k)]

    print(f"\n  AGENT TURN LATENCY - full turn incl. tool dispatch, {a.turns} turns")
    print("  " + "=" * 84)
    print(f"  {'Provider':<11}{'Model':<24}{'mean':>8}{'p50':>8}{'max':>8}"
          f"{'reqs':>7}{'grounded':>10}")
    print("  " + "-" * 84)
    rows = []
    for p in wanted:
        try:
            r = bench(p, a.turns)
            rows.append(r)
            print(f"  {r['provider']:<11}{r['model'][:23]:<24}{r['mean']:>7.2f}s"
                  f"{r['p50']:>7.2f}s{r['max']:>7.2f}s{r['requests']:>7}"
                  f"{str(r['grounding_clean']):>10}")
        except Exception as e:
            print(f"  {p:<11}{resolve_model(p)[:23]:<24}  ERR {str(e)[:40]}")
    if rows:
        best = min(rows, key=lambda r: r["mean"])
        print("  " + "-" * 84)
        print(f"\n  Fastest: {best['provider']} / {best['model']} "
              f"at {best['mean']:.2f}s mean per turn.")
        print("  A turn under ~1s feels like a conversation; past ~2.5s the "
              "retailer starts\n  talking over the agent and turn-taking breaks down.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
