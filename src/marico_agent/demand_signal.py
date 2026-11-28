"""Unmet demand: turning refusals into a revenue signal.

Most of this brief is about capturing orders. The commercially interesting
half is the orders the agent *cannot* capture.

When a human telecaller hits a stock-out they say "sorry, not available" and
the information dies on the call. An AI agent refuses the same order - but
it refuses in a structured way, every time, at 5 lakh calls a day. That makes
the stock-out itself a measurable, aggregatable demand signal flowing back up
to the distributor and to supply planning.

Two layers here:

1. `LostDemandLedger` - live, per call. Every refusal the authority layer
   issues is recorded with the quantity the retailer actually asked for.
2. `unmet_demand_table` / `national_summary` - standing analysis over the
   supplied workbook, pricing the stock-outs that already exist using each
   retailer's own historical velocity.

Both price demand at `Distributor_Billing_Price_INR`, the price Marico
actually realises, not MRP.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .data_layer import Repo

# A SKU is "at risk" when the distributor holds less than this many days of
# the demand its own retailers have historically shown.
COVER_DAYS_TARGET = 30.0


# ---------------------------------------------------------------------------
# 1. Live ledger - populated during calls
# ---------------------------------------------------------------------------
@dataclass
class LostDemandLedger:
    """Records demand the distributor could not supply, as it happens."""
    events: list[dict] = field(default_factory=list)

    def record(self, *, retailer_id: str, distributor_id: str, sku_id: str,
               label: str, requested_units: int, available_units: int,
               unit_price_inr: float, reason: str,
               plausible: bool = True, credible_ceiling: float | None = None) -> dict:
        """Record one refusal.

        `plausible` carries the authority layer's own sanity verdict. A
        mis-heard "fifty" for "fifteen", or a model hallucinating 100,000
        units, must NOT be allowed to inflate a demand forecast that supply
        planning will act on - one fat-finger would swamp a distributor's
        real signal. Implausible asks are still recorded, for audit and for
        ASR quality monitoring, but they are quarantined out of the value
        total and capped at the retailer's own credible ceiling.
        """
        asked = max(0, int(requested_units))
        avail = max(0, int(available_units))
        counted = asked
        if not plausible and credible_ceiling is not None:
            counted = min(asked, max(0, int(credible_ceiling)))
        shortfall = max(0, counted - avail)
        ev = {
            "retailer_id": retailer_id, "distributor_id": distributor_id,
            "sku_id": sku_id, "product": label, "reason": reason,
            "requested_units": asked,
            "available_units": avail,
            "counted_units": counted,
            "shortfall_units": shortfall,
            "lost_value_inr": round(shortfall * float(unit_price_inr), 2),
            "plausible": bool(plausible),
        }
        self.events.append(ev)
        return ev

    def summary(self) -> dict:
        """Only plausible demand contributes to the forecastable total."""
        good = [e for e in self.events if e["plausible"]]
        return {
            "events": len(self.events),
            "quarantined_implausible": len(self.events) - len(good),
            "lost_value_inr": round(sum(e["lost_value_inr"] for e in good), 2),
            "skus": sorted({e["sku_id"] for e in good}),
            "detail": self.events,
        }


# ---------------------------------------------------------------------------
# 2. Standing analysis over the supplied data
# ---------------------------------------------------------------------------
def _demand_by_distributor_sku(repo: Repo) -> dict[tuple[str, str], dict]:
    """Monthly unit demand per (distributor, SKU), from retailers' own history.

    Average_Monthly_Quantity_Units is given per retailer per SKU in
    Purchase_History, so a distributor's demand is the sum over the retailers
    it serves. No modelling, no assumed growth - just what the book says.
    """
    dist_of = {r["Retailer_ID"]: r["Distributor_ID"]
               for _, r in repo.retailers.iterrows()}
    out: dict[tuple[str, str], dict] = {}
    for _, h in repo.history.iterrows():
        rid, sku = h["Retailer_ID"], h["SKU_ID"]
        did = dist_of.get(rid)
        if did is None:
            continue
        rec = out.setdefault((did, sku), {"monthly_units": 0.0, "retailers": set()})
        rec["monthly_units"] += float(h["Average_Monthly_Quantity_Units"] or 0)
        rec["retailers"].add(rid)
    return out


def unmet_demand_table(repo: Repo) -> list[dict]:
    """Every (distributor, SKU) whose stock will not cover known demand."""
    demand = _demand_by_distributor_sku(repo)
    rows: list[dict] = []
    for (did, sku), d in demand.items():
        monthly = d["monthly_units"]
        if monthly <= 0:
            continue
        st = repo.stock(did, sku)
        avail = int(st["available_units"])
        p = repo.product(sku)
        if p is None:
            continue
        price = float(p["Distributor_Billing_Price_INR"])
        cover_days = (avail / monthly * 30.0) if monthly else float("inf")
        shortfall = max(0.0, monthly - avail)
        if shortfall <= 0:
            continue
        rows.append({
            "distributor_id": did,
            "sku_id": sku,
            "product": repo.product_label(sku),
            "stock_status": st["status"],
            "available_units": avail,
            "monthly_demand_units": round(monthly, 1),
            "retailers_affected": len(d["retailers"]),
            "days_of_cover": round(cover_days, 1),
            "shortfall_units": round(shortfall, 1),
            "revenue_at_risk_inr": round(shortfall * price, 2),
        })
    rows.sort(key=lambda r: -r["revenue_at_risk_inr"])
    return rows


def distributor_replenishment(repo: Repo, distributor_id: str) -> list[dict]:
    """The reorder list one distributor should act on, highest value first."""
    return [r for r in unmet_demand_table(repo)
            if r["distributor_id"] == distributor_id]


def national_summary(repo: Repo) -> dict:
    rows = unmet_demand_table(repo)
    out_of_stock = [r for r in rows if r["available_units"] == 0]
    return {
        "lines_at_risk": len(rows),
        "distributors_affected": len({r["distributor_id"] for r in rows}),
        "skus_affected": len({r["sku_id"] for r in rows}),
        "retailers_affected": sum(r["retailers_affected"] for r in rows),
        "hard_stockouts": len(out_of_stock),
        "monthly_revenue_at_risk_inr": round(
            sum(r["revenue_at_risk_inr"] for r in rows), 2),
        "monthly_revenue_at_risk_stockouts_only_inr": round(
            sum(r["revenue_at_risk_inr"] for r in out_of_stock), 2),
    }
