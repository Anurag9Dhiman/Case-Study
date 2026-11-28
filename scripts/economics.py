"""Unit economics and the 5-lakh-calls-per-day capacity model.

Every number here is an explicit, editable assumption. Run:
    python scripts/economics.py
"""
from __future__ import annotations

USD_INR = 88.0

# --- Claude pricing, $ per 1M tokens (Anthropic first-party, Nov 2026) -----
PRICES = {
    "claude-sonnet-5-5": {"in": 2.00, "out": 10.00, "cache_read": 0.10},
    "claude-haiku-5-5":  {"in": 0.10, "out": 0.50,  "cache_read": 0.01},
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

    # Blended routing: most calls are simple replenishment -> Haiku.
    split = 0.70
    blended = split * costs["claude-haiku-5-5"]["total_inr"] + \
              (1 - split) * costs["claude-sonnet-5-5"]["total_inr"]
    print(f"\n  Blended ({split:.0%} Haiku / {1-split:.0%} Sonnet routing): "
          f"INR {blended:.2f} per call")
    print(f"  Saving vs human: {(1 - blended / human):.0%} per call "
          f"({human - blended:.2f} INR)")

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
