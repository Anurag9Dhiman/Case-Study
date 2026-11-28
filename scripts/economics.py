"""Unit economics and the 5-lakh-calls-per-day capacity model.

Every number here is an explicit, editable assumption. Run:
    python scripts/economics.py
"""
from __future__ import annotations

USD_INR = 88.0

# --- List pricing, USD per 1M tokens --------------------------------------
# Gemini: aistudio.google.com/docs/pricing, read 2026-11-28. Output prices
# INCLUDE thinking tokens. NOTE the promotional step: Gemini 3.6/3.8 Flash
# input is $0.75 through 2026-12-31 and $1.50 from 2027-01-01, with output
# $3.75 -> $7.50. The 2027 rates are modelled below as `_2027` so the pilot
# is not costed on a price that expires five weeks after this submission.
# Anthropic: first-party list pricing, Nov 2026.
PRICES = {
    "gemini-3.5-flash-lite":      {"in": 0.30, "out": 2.50,  "cache_read": 0.03},
    "gemini-3.8-flash":           {"in": 0.75, "out": 3.75,  "cache_read": 0.075},
    "gemini-3.8-flash_2027":      {"in": 1.50, "out": 7.50,  "cache_read": 0.15},
    "claude-haiku-5-5":           {"in": 0.10, "out": 0.50,  "cache_read": 0.01},
    "claude-sonnet-5-5":          {"in": 2.00, "out": 10.00, "cache_read": 0.10},
}

# Routing: the measured shape of this dataset is that most calls are plain
# replenishment, which a cheap fast model handles correctly because the
# commercial decisions are made in the tool layer, not by the model.
ROUTES = {
    "Gemini (primary)":   ("gemini-3.5-flash-lite", "gemini-3.8-flash", 0.70),
    "Gemini (2027 rates)": ("gemini-3.5-flash-lite", "gemini-3.8-flash_2027", 0.70),
    "Claude (failover)":  ("claude-haiku-5-5", "claude-sonnet-5-5", 0.70),
}

# --- Per-call token profile (measured shape of a ~3 min replenishment call)
CALL = {
    "turns": 12,              # LLM round-trips incl. tool results
    "cached_prefix": 2_600,   # system prompt + 16 tool schemas, identical every turn
    "fresh_input": 22_000,    # cumulative uncached conversation + tool results
    "output": 1_800,          # agent speech + tool-call arguments
    "minutes": 3.0,
}

# --- Non-LLM per-minute costs, INR ----------------------------------------
TELEPHONY_INR_MIN = 0.65   # Indian cloud-telephony outbound
STT_INR_MIN = 0.35
TTS_INR_MIN = 0.30

# --- Human baseline --------------------------------------------------------
HUMAN_CTC_MONTH = 25_000
HUMAN_CALLS_DAY = 55
HUMAN_WORKDAYS = 22


def llm_cost_inr(model: str) -> float:
    p = PRICES[model]
    usd = (
        CALL["cached_prefix"] * CALL["turns"] / 1e6 * p["cache_read"]
        + CALL["fresh_input"] / 1e6 * p["in"]
        + CALL["output"] / 1e6 * p["out"]
    )
    return usd * USD_INR


def call_cost(model: str) -> dict:
    llm = llm_cost_inr(model)
    voice = (TELEPHONY_INR_MIN + STT_INR_MIN + TTS_INR_MIN) * CALL["minutes"]
    return {"model": model, "llm_inr": llm, "voice_inr": voice, "total_inr": llm + voice}


def main():
    print("\n" + "=" * 72)
    print("  MARICO AI TELECALLING - UNIT ECONOMICS")
    print("=" * 72)

    print(f"\n  Per-call token profile: {CALL['turns']} turns, "
          f"{CALL['cached_prefix']:,} cached prefix, {CALL['fresh_input']:,} fresh in, "
          f"{CALL['output']:,} out, {CALL['minutes']} min\n")

    print(f"  {'Model':<20}{'LLM INR':>10}{'Voice INR':>12}{'Total INR':>12}")
    print("  " + "-" * 54)
    costs = {}
    for m in PRICES:
        c = call_cost(m)
        costs[m] = c
        print(f"  {m:<20}{c['llm_inr']:>10.2f}{c['voice_inr']:>12.2f}{c['total_inr']:>12.2f}")

    human = HUMAN_CTC_MONTH / (HUMAN_CALLS_DAY * HUMAN_WORKDAYS)
    print(f"  {'human telecaller':<20}{'-':>10}{'-':>12}{human:>12.2f}  "
          f"(INR {HUMAN_CTC_MONTH:,}/mo, {HUMAN_CALLS_DAY} calls/day)")

    # Blended routing, per platform. The agent runs on either vendor behind
    # one interface, so this is a procurement choice and not a rewrite.
    print(f"\n  {'Blended route':<24}{'Split':>8}{'INR/call':>12}{'vs human':>12}")
    print("  " + "-" * 56)
    blends = {}
    for label, (cheap, rich, split) in ROUTES.items():
        b = split * costs[cheap]["total_inr"] + (1 - split) * costs[rich]["total_inr"]
        blends[label] = b
        print(f"  {label:<24}{f'{split:.0%}/{1-split:.0%}':>8}"
              f"{b:>12.2f}{(1 - b / human):>11.0%}")
    blended = blends["Gemini (primary)"]
    print(f"\n  Costed on the Gemini primary route: INR {blended:.2f} per call "
          f"({(1 - blended / human):.0%} below a human telecaller).")

    # --- Capacity ---------------------------------------------------------
    print("\n" + "=" * 72)
    print("  CAPACITY MODEL - 5 LAKH CALLS PER DAY")
    print("=" * 72)
    calls = 500_000
    print(f"\n  {'Window':<10}{'Call-min/day':>16}{'Concurrent lines':>20}"
          f"{'Telephony ports':>18}")
    print("  " + "-" * 64)
    for hours in (6, 8, 10):
        cm = calls * CALL["minutes"]
        conc = cm / (hours * 60)
        print(f"  {hours}h{'':<7}{cm:>16,.0f}{conc:>20,.0f}{conc * 1.3:>18,.0f}")
    print("\n  (Telephony ports include a 1.3x headroom factor for retries and ring time.)")

    daily = calls * blended
    print(f"\n  Daily cost at 5 lakh calls: INR {daily:,.0f} "
          f"({daily / 1e5:.2f} lakh)")
    print(f"  Annual (300 calling days):  INR {daily * 300 / 1e7:,.1f} crore")
    human_equiv = calls / HUMAN_CALLS_DAY
    print(f"  Human headcount equivalent: {human_equiv:,.0f} telecallers "
          f"(INR {human_equiv * HUMAN_CTC_MONTH * 12 / 1e7:,.0f} crore/yr)")

    # --- Revenue upside ---------------------------------------------------
    print("\n" + "=" * 72)
    print("  REVENUE UPSIDE (illustrative, on 5 lakh calls/day)")
    print("=" * 72)
    aov = 4_000          # typical order value in the supplied data
    base_conv = 0.30     # human telecalling conversion
    for lift_conv, lift_aov, label in [
        (0.00, 0.00, "baseline (human parity)"),
        (0.03, 0.04, "conservative: +3pp conversion, +4% AOV"),
        (0.06, 0.08, "target: +6pp conversion, +8% AOV"),
    ]:
        orders = calls * (base_conv + lift_conv)
        value = orders * aov * (1 + lift_aov)
        print(f"  {label:<42} INR {value / 1e7:>8,.1f} cr/day")
    print()


if __name__ == "__main__":
    main()
