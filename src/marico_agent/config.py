"""Central configuration and documented data assumptions."""
from __future__ import annotations
import os
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKBOOK = ROOT / "data" / "Marico_Synthetic_Data_Final_Excel_Data.xlsx"

MODEL = os.getenv("MARICO_MODEL", "claude-sonnet-5-5")
MAX_TOKENS = 1024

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

# Voice calls are latency-critical; low effort keeps turn latency down.
EFFORT = os.getenv("MARICO_EFFORT", "low")
