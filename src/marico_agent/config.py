"""Central configuration and documented data assumptions."""
from __future__ import annotations
import os
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKBOOK = ROOT / "data" / "Marico_Synthetic_Data_Final_Excel_Data.xlsx"

# Load credentials here, at the lowest level, so every entry point - server,
# CLI, test runner - picks them up identically. Keys live only in .env, which
# is git-ignored and mode 600.
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:  # pragma: no cover
    pass

# --- Licensed LLM platform ------------------------------------------------
# Two licensed platforms are wired up behind one interface (see llm.py).
# The tool layer holds all commercial authority, so the model is a swappable
# part - and the guardrail suite proves it by running against either one.
# gemini-3.5-flash is the measured choice, not the newest one. Probed 6
# concurrent turns per model on this project's quota (2026-11-28):
#   gemini-3.5-flash   6/6 ok, p50 2.73s, max 3.92s
#   gemini-3.8-flash   2/6 ok, p50 125s   (HTTP 503 "high traffic")
#   gemini-4-*         0/6   (HTTP 429 quota)
# A retailer hangs up long before 125s, so availability and turn latency
# decide the primary. See GeminiProvider.FALLBACKS for the failover chain.
GEMINI_MODEL = os.getenv("MARICO_GEMINI_MODEL", "gemini-3.5-flash")
ANTHROPIC_MODEL = os.getenv("MARICO_ANTHROPIC_MODEL", "claude-sonnet-5-5")
MAX_TOKENS = 2048


def resolve_provider() -> str:
    """Pick a provider: explicit setting first, else whichever key is present."""
    explicit = os.getenv("MARICO_PROVIDER")
    if explicit:
        return explicit.strip().lower()
    if os.getenv("GEMINI_API_KEY"):
        return "gemini"
    if os.getenv("ANTHROPIC_API_KEY"):
        return "anthropic"
    return "gemini"


def resolve_model(provider: str | None = None) -> str:
    return ANTHROPIC_MODEL if (provider or resolve_provider()) in (
        "anthropic", "claude") else GEMINI_MODEL


# Back-compat alias for scripts that imported MODEL directly.
MODEL = resolve_model()

# --- Documented assumptions (see README "Assumptions") -------------------
# The inventory snapshot in the workbook is dated 2026-11-20. We freeze
# "today" to that date so that Days_Since_Last_Order, the stock snapshot and
# the calling windows are all internally consistent. Change DATA_AS_OF to
# re-base the whole decision layer against a newer extract.
DATA_AS_OF = date(2026, 11, 20)

# No case/box conversion factor exists anywhere in the supplied data.
# The agent must therefore CLARIFY rather than assume (Call_Scenarios CS07).
CASE_CONVERSION_KNOWN = False

# Safety ceiling: never let a single line exceed this multiple of the
# retailer's historical average monthly quantity without explicit re-confirmation.
QTY_SANITY_MULTIPLE = 5.0
# Never commit more than this share of a distributor's stock to one retailer.
MAX_STOCK_SHARE = 0.5

LANG_CODES = {
    "Hindi": "hi-IN", "English": "en-IN", "Tamil": "ta-IN", "Telugu": "te-IN",
    "Kannada": "kn-IN", "Malayalam": "ml-IN", "Marathi": "mr-IN",
    "Gujarati": "gu-IN", "Bengali": "bn-IN", "Odia": "or-IN", "Assamese": "as-IN",
}

# Voice calls are latency-critical; a retailer will not wait on hold while the
# model reasons. "low" maps to Gemini thinking_level=low and Claude effort=low.
EFFORT = os.getenv("MARICO_EFFORT", "low")
