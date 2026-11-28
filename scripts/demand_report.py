"""Distributor replenishment report, built from refused demand.

    python scripts/demand_report.py              # national picture
    python scripts/demand_report.py D005         # one distributor's reorder list

This is the half of the brief nobody is asked for. Capturing orders is the
visible job; the by-product is that every refusal is measured. Run at scale
this is the only instrument in general trade that sees demand which never
became a transaction - a human telecaller says "not available" and the
information dies on the call.

Everything below is computed from the supplied workbook. Demand is each
retailer's own Average_Monthly_Quantity_Units; value is
Distributor_Billing_Price_INR, the price Marico realises, not MRP.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from marico_agent.data_layer import load_repo                      # noqa: E402
from marico_agent.demand_signal import (                           # noqa: E402
    distributor_replenishment, national_summary, unmet_demand_table)


def inr(x: float) -> str:
    return f"{x:,.0f}"


def main() -> int:
    repo = load_repo()
    who = sys.argv[1].upper() if len(sys.argv) > 1 else None

    if who:
        rows = distributor_replenishment(repo, who)
        print(f"\n  REPLENISHMENT PRIORITY - {who}")
        print("  " + "=" * 92)
        if not rows:
            print("  Stock covers all known demand. Nothing to reorder.\n")
            return 0
        print(f"  {'SKU':<6}{'Product':<34}{'Status':<14}{'Have':>6}"
              f"{'Need/mo':>9}{'Cover':>8}{'At risk':>12}")
        print("  " + "-" * 92)
        for r in rows:
            print(f"  {r['sku_id']:<6}{r['product'][:33]:<34}{r['stock_status']:<14}"
                  f"{r['available_units']:>6}{r['monthly_demand_units']:>9.0f}"
                  f"{r['days_of_cover']:>7.0f}d{inr(r['revenue_at_risk_inr']):>12}")
        tot = sum(r["revenue_at_risk_inr"] for r in rows)
        print("  " + "-" * 92)
        print(f"  {len(rows)} lines below one month of cover. "
              f"Revenue at risk: INR {inr(tot)} per month.\n")
        return 0

    s = national_summary(repo)
    rows = unmet_demand_table(repo)
    print("\n  UNMET DEMAND ACROSS THE SUPPLIED NETWORK")
    print("  " + "=" * 92)
    print(f"""
  {s['lines_at_risk']} distributor-SKU lines hold less than one month of the demand
  their own retailers have already shown.

    Hard stock-outs (zero units)      {s['hard_stockouts']}
    Distributors affected             {s['distributors_affected']} of 10
    SKUs affected                     {s['skus_affected']} of 20
    Retailer-SKU relationships hit    {s['retailers_affected']}

    Revenue at risk, per month        INR {inr(s['monthly_revenue_at_risk_inr'])}
      of which hard stock-outs        INR {inr(s['monthly_revenue_at_risk_stockouts_only_inr'])}
""")
    print(f"  Top 12 reorder lines by value at risk")
    print("  " + "-" * 92)
    print(f"  {'Dist':<6}{'SKU':<6}{'Product':<34}{'Status':<14}{'Have':>6}"
          f"{'Need/mo':>9}{'At risk':>13}")
    for r in rows[:12]:
        print(f"  {r['distributor_id']:<6}{r['sku_id']:<6}{r['product'][:33]:<34}"
              f"{r['stock_status']:<14}{r['available_units']:>6}"
              f"{r['monthly_demand_units']:>9.0f}{inr(r['revenue_at_risk_inr']):>13}")

    print(f"""
  How to read this
  ----------------
  This is a 100-retailer sample. It is NOT valid to multiply it up to 5 lakh
  retailers: stock-outs are specific to a distributor's own replenishment
  cycle, and this book is a snapshot dated {repo.stock('D001', 'P001')['as_of']}. The defensible claim is
  the mechanism, not the extrapolation - at 5 lakh retailers the same agent
  measures the real number continuously, per distributor, per SKU, per day,
  which is something no human telecalling floor can produce.

  Implausible quantities are quarantined before they reach this table (see
  demand_signal.LostDemandLedger): one mis-heard "fifty" for "fifteen" must
  never move a supply plan.
""")
    return 0


if __name__ == "__main__":
    sys.exit(main())
