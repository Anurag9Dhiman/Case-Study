"""Deterministic commercial decision engine.

Answers the five business questions the brief asks:
  when to call, what to recommend, how much, when to cross-sell, when to escalate.
No LLM is involved here. The model may *propose*; this module *rules*.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from functools import lru_cache

from .config import DATA_AS_OF, MAX_STOCK_SHARE, QTY_SANITY_MULTIPLE
from .data_layer import Repo

# Cross_Sell_Opportunity is a free-text hint. Map it to candidate SKUs so we can
# verify supplyability before ever pitching it. (3 retailers in the supplied data
# are pointed at a cross-sell their own distributor has zero stock of.)
CROSS_SELL_SKUS = {
    "Saffola Gold replenishment": ["P006", "P007"],
    "Parachute 200 ml to 500 ml trade-up": ["P001"],
    "Livon / Set Wet personal care cross-sell": ["P012", "P013", "P014", "P015"],
    "Saffola Oats cross-sell": ["P009", "P010", "P011"],
    "No clear opportunity": [],
}


# --------------------------------------------------------------------------
# 1. WHEN TO CALL
# --------------------------------------------------------------------------
def call_priority(repo: Repo, retailer_id: str) -> dict:
    """Score a retailer for outbound calling. DNC is a hard gate, not a penalty."""
    r = repo.retailer(retailer_id)
    if r is None:
        return {"callable": False, "reason": "unknown_retailer", "score": 0.0}

    if str(r.get("Do_Not_Call_Flag", "No")).strip().lower() == "yes":
        return {
            "callable": False,
            "reason": "do_not_call_flag",
            "score": 0.0,
            "explain": f"{r['Retailer_Name']} is flagged Do-Not-Call. Outbound calling is blocked.",
        }

    h = repo.history_for(retailer_id)
    freq = float(r.get("Purchase_Frequency_Days") or 30)
    days = float(h.Days_Since_Last_Order.min()) if not h.empty else freq

    # Replenishment urgency: >1.0 means the retailer is overdue a reorder.
    urgency = days / freq if freq else 1.0
    value = float(r.get("Typical_Order_Value_INR") or 0)

    # Can the distributor actually serve a meaningful basket right now?
    basket = recommend_basket(repo, retailer_id)
    fill_rate = (
        sum(1 for b in basket if b["available_units"] > 0) / len(basket) if basket else 0.0
    )

    score = round(min(urgency, 3.0) * 0.5 + min(value / 10000, 1.0) * 0.3 + fill_rate * 0.2, 4)
    return {
        "callable": True,
        "score": score,
        "days_since_last_order": days,
        "purchase_frequency_days": freq,
        "overdue_days": round(days - freq, 1),
        "urgency_ratio": round(urgency, 2),
        "typical_order_value_inr": value,
        "serviceable_fill_rate": round(fill_rate, 2),
        "preferred_calling_window": r.get("Preferred_Calling_Window"),
        "explain": (
            f"Last ordered {days:.0f}d ago against a {freq:.0f}d cycle "
            f"({'overdue' if days > freq else 'on cycle'}); "
            f"typical order INR {value:,.0f}; {fill_rate:.0%} of the due basket is in stock."
        ),
    }


def call_list(repo: Repo, limit: int = 20) -> list[dict]:
    """Ranked outbound calling list, DNC-filtered."""
    rows = []
    for rid in repo.retailers.Retailer_ID:
        p = call_priority(repo, rid)
        if not p["callable"]:
            continue
        r = repo.retailer(rid)
        rows.append({
            "retailer_id": rid, "name": r["Retailer_Name"], "city": r["City"],
            "language": r["Preferred_Language"], "window": p["preferred_calling_window"],
            "score": p["score"], "overdue_days": p["overdue_days"],
        })
    return sorted(rows, key=lambda x: -x["score"])[:limit]


# --------------------------------------------------------------------------
# 2/3. WHAT AND HOW MUCH TO RECOMMEND
# --------------------------------------------------------------------------
def suggest_quantity(repo: Repo, retailer_id: str, sku_id: str) -> dict:
    """How much to recommend: cycle-adjusted replenishment, capped by stock."""
    h = repo.history_for(retailer_id)
    row = h[h.SKU_ID == sku_id]
    r = repo.retailer(retailer_id)
    dist = r["Distributor_ID"]
    stock = repo.stock(dist, sku_id)["available_units"]

    if row.empty:
        base = 1
        basis = "no purchase history for this SKU; starter quantity"
    else:
        rec = row.iloc[0]
        last = float(rec.Last_Order_Quantity_Units or 0)
        avg = float(rec.Average_Monthly_Quantity_Units or 0)
        days = float(rec.Days_Since_Last_Order or 0)
        freq = float(r.get("Purchase_Frequency_Days") or 30)
        # Scale the usual order by how much of the cycle has elapsed (0.75x - 1.5x).
        factor = max(0.75, min(1.5, days / freq if freq else 1.0))
        base = max(1, round(max(last, avg) * factor))
        basis = (
            f"last order {last:.0f}, monthly avg {avg:.0f}, {days:.0f}d into a "
            f"{freq:.0f}d cycle -> x{factor:.2f}"
        )

    capped = min(base, max(0, int(stock * MAX_STOCK_SHARE)) or stock)
    return {
        "sku_id": sku_id, "suggested_units": int(max(0, capped)),
        "uncapped_suggestion": int(base), "available_units": stock,
        "stock_capped": capped < base, "basis": basis,
    }


def recommend_basket(repo: Repo, retailer_id: str, top_n: int = 5) -> list[dict]:
    """Replenishment basket, ranked by how overdue each SKU is. Stock-aware."""
    r = repo.retailer(retailer_id)
    if r is None:
        return []
    dist = r["Distributor_ID"]
    freq = float(r.get("Purchase_Frequency_Days") or 30)
    out = []
    for _, row in repo.history_for(retailer_id).iterrows():
        st = repo.stock(dist, row.SKU_ID)
        days = float(row.Days_Since_Last_Order or 0)
        out.append({
            "sku_id": row.SKU_ID,
            "label": f"{row.Product_Name} {row.Pack_Size}",
            "brand": row.Brand,
            "last_order_units": int(row.Last_Order_Quantity_Units or 0),
            "avg_monthly_units": int(row.Average_Monthly_Quantity_Units or 0),
            "days_since_last_order": int(days),
            "due_ratio": round(days / freq, 2) if freq else 0,
            "available_units": st["available_units"],
            "stock_status": st["status"],
            "billing_price_inr": float(row.Distributor_Billing_Price_INR),
        })
    out.sort(key=lambda x: (-x["due_ratio"], -x["avg_monthly_units"]))
    return out[:top_n]


# --------------------------------------------------------------------------
# 4. WHEN TO CROSS-SELL
# --------------------------------------------------------------------------
def cross_sell(repo: Repo, retailer_id: str, already_in_order: list[str] | None = None) -> dict:
    """At most ONE cross-sell, and only if the distributor can actually ship it.

    Guards against the data trap where Cross_Sell_Opportunity points a retailer
    at a SKU their own distributor has zero units of.
    """
    already = set(already_in_order or [])
    r = repo.retailer(retailer_id)
    if r is None:
        return {"offer": False, "reason": "unknown_retailer"}

    hint = str(r.get("Cross_Sell_Opportunity", "")).strip()
    dist = r["Distributor_ID"]
    candidates = CROSS_SELL_SKUS.get(hint, [])
    if not candidates:
        return {"offer": False, "reason": "no_clear_opportunity", "hint": hint}

    bought = repo.bought_skus(retailer_id)
    viable = []
    for sku in candidates:
        if sku in already:
            continue
        st = repo.stock(dist, sku)
        if st["available_units"] <= 0:
            continue
        p = repo.product(sku)
        viable.append({
            "sku_id": sku, "label": f"{p['Product_Name']} {p['Pack_Size']}",
            "available_units": st["available_units"],
            "billing_price_inr": float(p["Distributor_Billing_Price_INR"]),
            "previously_bought": sku in bought,
        })

    if not viable:
        return {
            "offer": False, "reason": "cross_sell_out_of_stock", "hint": hint,
            "explain": f"Cross-sell '{hint}' suppressed: {dist} has no stock of {candidates}.",
        }

    # Prefer a SKU they have bought before (warm) over a cold introduction.
    viable.sort(key=lambda x: (not x["previously_bought"], -x["available_units"]))
    best = viable[0]
    sug = suggest_quantity(repo, retailer_id, best["sku_id"])
    return {
        "offer": True, "hint": hint, "sku_id": best["sku_id"], "label": best["label"],
        "suggested_units": max(1, sug["suggested_units"]),
        "available_units": best["available_units"],
        "billing_price_inr": best["billing_price_inr"],
        "rationale": (
            "previously purchased - replenishment"
            if best["previously_bought"] else "new to this outlet - assortment expansion"
        ),
    }


# --------------------------------------------------------------------------
# SKU RESOLUTION  (Call_Scenarios CS12: "Parachute small bottle")
# --------------------------------------------------------------------------
_SIZE_WORDS = {
    "small": ["200 ml", "50 ml", "100 g", "40 g"],
    "chhota": ["200 ml", "50 ml", "100 g", "40 g"],
    "big": ["1 litre", "5 litre", "1 kg"],
    "bada": ["1 litre", "5 litre", "1 kg"],
    "large": ["1 litre", "5 litre", "1 kg"],
}


def _pack_tokens(text: str) -> list[str]:
    """Pull explicit pack sizes like '500 ml', '1 litre', '1kg' out of free text."""
    t = text.lower().replace("ltr", "litre").replace("lt", "litre")
    found = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(ml|litre|l|kg|g)\b", t):
        num, unit = m.group(1), m.group(2)
        num = num.rstrip("0").rstrip(".") if "." in num else num
        unit = {"l": "litre"}.get(unit, unit)
        found.append(f"{num} {unit}")
    return found


def resolve_sku(repo: Repo, text: str, retailer_id: str | None = None) -> dict:
    """Map a spoken product phrase to exactly one SKU, or ask for clarification."""
    t = text.lower().strip()
    prods = repo.products.copy()

    # Score by how well the product's own name is covered by what was said,
    # and penalise name words the retailer did NOT say.
    #
    # The previous version excluded "coconut" from matching, on the theory
    # that it is too common to be distinctive. That made
    # "Parachute coconut oil 200 ml" permanently ambiguous between P002
    # (Parachute Coconut Oil), P004 (Advansed Jasmine) and P005 (Aloe Vera) -
    # all Parachute, all 200 ml, all scoring on brand alone. The agent asked
    # for clarification, got it, still could not resolve, and escalated a
    # perfectly ordinary order. Found by running the live scenario suite.
    #
    # Commonness is handled by the missing-word penalty instead: a word only
    # helps the product whose name contains it, and a product is penalised
    # for name words that were not spoken.
    scored = []
    for _, p in prods.iterrows():
        brand = str(p.Brand).lower()
        brand_hit = brand in t
        name_words = {w for w in str(p.Product_Name).lower().split()
                      if len(w) > 2 and w not in brand.split()}
        matched = {w for w in name_words if re.search(rf"\b{re.escape(w)}\b", t)}
        missing = name_words - matched
        s = (3 if brand_hit else 0) + 2 * len(matched) - len(missing)
        if brand_hit or matched:
            scored.append((s, p))
    if not scored:
        return {"status": "not_found", "query": text,
                "message": f"No Marico SKU matches '{text}'."}

    best = max(s for s, _ in scored)
    cands = [p for s, p in scored if s == best]



    # Narrow by an explicitly spoken pack size.
    packs = _pack_tokens(t)
    if packs:
        exact = [p for p in cands if str(p.Pack_Size).lower() in packs]
        if exact:
            # Narrow, but do NOT return here: the cross-brand safety check
            # below still has to run. Returning early from this branch is what
            # let "coconut oil 200 ml" silently resolve to Parachute.
            cands = exact

    # Vague size words ("small bottle") narrow but must NOT auto-pick (CS12).
    for word, sizes in _SIZE_WORDS.items():
        if re.search(rf"\b{word}\b", t):
            narrowed = [p for p in cands if str(p.Pack_Size).lower() in sizes]
            if narrowed:
                cands = narrowed
            break

    # Safety, applied after narrowing: if a close scorer is a DIFFERENT brand
    # and fits the same spoken pack size, this is a real ambiguity, not a
    # resolution. "coconut oil 200 ml" must ask Parachute or Nihar rather
    # than silently pick the market leader.
    if len(cands) == 1 and not str(cands[0].Brand).lower() in t:
        same_pack = str(cands[0].Pack_Size).lower()
        rival = [p for sc, p in scored
                 if sc >= best - 1
                 and p.SKU_ID != cands[0].SKU_ID
                 and str(p.Brand).lower() != str(cands[0].Brand).lower()
                 and str(p.Pack_Size).lower() == same_pack]
        if rival:
            cands = cands + rival

    if len(cands) == 1:
        return {"status": "resolved", "sku_id": cands[0].SKU_ID,
                "label": f"{cands[0].Product_Name} {cands[0].Pack_Size}"}

    options = [{"sku_id": p.SKU_ID, "label": f"{p.Product_Name} {p.Pack_Size}",
                "pack_size": p.Pack_Size} for p in cands]
    if retailer_id:  # surface what this outlet actually buys first
        bought = repo.bought_skus(retailer_id)
        options.sort(key=lambda o: o["sku_id"] not in bought)
    return {
        "status": "ambiguous", "query": text, "options": options[:4],
        "message": "Multiple pack sizes match. Ask the retailer which pack size they mean "
                   "before adding anything to the order.",
    }


# --------------------------------------------------------------------------
# QUANTITY RESOLUTION  (CS07 box-vs-piece, CS11 'a few more')
# --------------------------------------------------------------------------
_NUM_WORDS = {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "char": 4, "paanch": 5, "panch": 5,
    "chhe": 6, "che": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10, "dus": 10,
    "gyarah": 11, "barah": 12, "baarah": 12, "pandrah": 15, "bees": 20, "bis": 20,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20,
    "dozen": 12, "darjan": 12,
}
_VAGUE = [
    r"\bkuch\b", r"\bthoda\b", r"\bzyada\b", r"\bzyaada\b", r"\ba few\b", r"\bsome\b",
    r"\bmore than last\b", r"\bpichhli baar se\b", r"\bas usual\b", r"\busual\b",
    r"\bnormal\b", r"\bhamesha\b", r"\bbit more\b", r"\bextra\b",
]
_CASE_WORDS = r"\b(box|boxes|case|cases|carton|cartons|peti|petiyan|dabba|crate)\b"


def _pack_litres(pack_size: str) -> float | None:
    m = re.match(r"(\d+(?:\.\d+)?)\s*(ml|litre|l)\b", str(pack_size).lower())
    if not m:
        return None
    v = float(m.group(1))
    return v / 1000 if m.group(2) == "ml" else v


def resolve_quantity(repo: Repo, text: str, sku_id: str,
                     retailer_id: str | None = None) -> dict:
    """Turn a spoken quantity into sellable units, or demand clarification.

    Returns status: resolved | needs_clarification | not_found
    """
    t = " " + text.lower().strip() + " "
    p = repo.product(sku_id)
    if p is None:
        return {"status": "not_found", "message": f"Unknown SKU {sku_id}"}
    unit = str(p["Selling_Unit"])

    # --- numeric value -----------------------------------------------------
    m = re.search(r"(\d+(?:\.\d+)?)", t)
    num = float(m.group(1)) if m else None
    if num is None:
        for w, v in _NUM_WORDS.items():
            if re.search(rf"\b{w}\b", t):
                num = float(v)
                break

    # --- CS07: boxes/cases have no conversion factor in the data ----------
    if re.search(_CASE_WORDS, t):
        return {
            "status": "needs_clarification", "reason": "case_conversion_unknown",
            "spoken_number": num, "selling_unit": unit,
            "message": (
                f"The retailer asked in boxes/cases. No case-pack conversion exists in the "
                f"product master, so the number of {unit}s per box is unknown. Ask how many "
                f"{unit}s are in a box, or ask them to confirm the quantity in {unit}s. "
                f"Do not assume a conversion."
            ),
        }

    # --- CS11: vague comparatives must not be guessed ---------------------
    if any(re.search(v, t) for v in _VAGUE) and num is None:
        hint = None
        if retailer_id:
            h = repo.history_for(retailer_id)
            row = h[h.SKU_ID == sku_id]
            if not row.empty:
                hint = int(row.iloc[0].Last_Order_Quantity_Units or 0)
        return {
            "status": "needs_clarification", "reason": "vague_quantity",
            "last_order_units": hint, "selling_unit": unit,
            "message": (
                f"Quantity is vague. Do not infer a number. Offer the last order quantity "
                f"({hint} {unit}s) as a reference point and ask for an exact figure."
                if hint else "Quantity is vague. Ask the retailer for an exact number."
            ),
        }

    if num is None:
        return {"status": "needs_clarification", "reason": "no_number_detected",
                "selling_unit": unit, "message": "No quantity understood. Ask the retailer to repeat it."}

    # --- litre phrasing on litre-denominated packs (README unit rule) -----
    units = num
    note = None
    if re.search(r"\b(litre|litres|liter|liters|l)\b", t) and not re.search(r"\bml\b", t):
        lpu = _pack_litres(p["Pack_Size"])
        if lpu:
            if abs(num / lpu - round(num / lpu)) > 1e-6:
                return {
                    "status": "needs_clarification", "reason": "litre_not_divisible",
                    "message": (
                        f"{num:g} litres does not divide into {p['Pack_Size']} packs. "
                        f"Ask the retailer to confirm the number of packs."
                    ),
                }
            units = round(num / lpu)
            note = f"{num:g} litres of a {p['Pack_Size']} pack = {units:g} {unit}(s)"

    if units != int(units) or units <= 0:
        return {"status": "needs_clarification", "reason": "non_integer_units",
                "message": f"Quantity must be a whole number of {unit}s. Please confirm."}

    return {"status": "resolved", "units": int(units), "selling_unit": unit,
            "interpretation": note or f"{int(units)} {unit}(s)"}


@lru_cache(maxsize=1)
def _catalogue_qty_ceiling() -> float:
    """A credible upper bound on ONE order line, learned from the book itself.

    Needed because a retailer ordering a SKU for the first time has no
    personal average to check against - and that is exactly the case where a
    mis-heard "fifty" for "fifteen" would otherwise sail straight through.
    The 99th percentile of every order quantity in Purchase_History is the
    most defensible bound available: it is observed, not assumed.
    """
    import numpy as np

    from .data_layer import load_repo
    repo = load_repo()
    q = repo.history["Last_Order_Quantity_Units"].astype(float)
    a = repo.history["Average_Monthly_Quantity_Units"].astype(float)
    return float(max(np.percentile(q, 99), np.percentile(a, 99)))


def sanity_check_quantity(repo: Repo, retailer_id: str, sku_id: str, units: int) -> dict:
    """Flag implausibly large orders for re-confirmation (ASR mishears '50' for '15')."""
    h = repo.history_for(retailer_id)
    row = h[h.SKU_ID == sku_id]

    if row.empty:
        # No history for this retailer+SKU: fall back to the catalogue-wide
        # ceiling rather than waving the quantity through unchecked.
        ceiling = _catalogue_qty_ceiling() * QTY_SANITY_MULTIPLE
        if units > ceiling:
            return {
                "plausible": False, "avg_monthly_units": _catalogue_qty_ceiling(),
                "basis": "catalogue_p99",
                "message": (
                    f"{units} units is far beyond anything in this catalogue's order "
                    f"history (99th percentile is {_catalogue_qty_ceiling():.0f} units), "
                    f"and this outlet has never bought this SKU. Read the number back "
                    f"digit by digit and confirm before accepting."
                ),
            }
        return {"plausible": True, "basis": "no_history"}

    avg = float(row.iloc[0].Average_Monthly_Quantity_Units or 0)
    if avg and units > avg * QTY_SANITY_MULTIPLE:
        return {
            "plausible": False, "avg_monthly_units": avg, "basis": "retailer_average",
            "message": (
                f"{units} units is {units / avg:.0f}x this outlet's monthly average of "
                f"{avg:.0f}. Read the number back and confirm before accepting."
            ),
        }
    return {"plausible": True, "basis": "retailer_average"}
