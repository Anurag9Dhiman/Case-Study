"""Workbook -> in-memory repository.

Single source of truth for every commercial fact the agent is allowed to use.
Nothing in this module calls an LLM: it is deterministic and unit-testable.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import pandas as pd

from .config import WORKBOOK


def _norm(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s)).strip()


@dataclass
class Repo:
    retailers: pd.DataFrame
    products: pd.DataFrame
    history: pd.DataFrame
    inventory: pd.DataFrame
    prefs: pd.DataFrame
    scenarios: pd.DataFrame
    _stock: dict = field(default_factory=dict)

    # ---------- retailer ----------
    def retailer(self, retailer_id: str) -> dict | None:
        r = self.retailers[self.retailers.Retailer_ID == retailer_id]
        if r.empty:
            return None
        row = r.iloc[0].to_dict()
        p = self.prefs[self.prefs.Retailer_ID == retailer_id]
        if not p.empty:
            row.update(p.iloc[0].to_dict())
        return row

    def find_retailers_by_name(self, name: str) -> list[dict]:
        n = _norm(name).lower()
        hits = self.retailers[self.retailers.Retailer_Name.str.lower().str.contains(n, regex=False)]
        return hits.to_dict("records")

    # ---------- product ----------
    def product(self, sku_id: str) -> dict | None:
        p = self.products[self.products.SKU_ID == sku_id]
        return None if p.empty else p.iloc[0].to_dict()

    def product_label(self, sku_id: str) -> str:
        p = self.product(sku_id)
        return f"{p['Product_Name']} {p['Pack_Size']}" if p else sku_id

    # ---------- inventory ----------
    def stock(self, distributor_id: str, sku_id: str) -> dict:
        key = (distributor_id, sku_id)
        if not self._stock:
            for _, r in self.inventory.iterrows():
                self._stock[(r.Distributor_ID, r.SKU_ID)] = {
                    "available_units": int(r.Available_Stock_Units),
                    "status": r.Stock_Status,
                    "as_of": str(r.Last_Updated)[:10],
                }
        return self._stock.get(key, {"available_units": 0, "status": "Not carried", "as_of": None})

    # ---------- history ----------
    def history_for(self, retailer_id: str) -> pd.DataFrame:
        h = self.history[self.history.Retailer_ID == retailer_id]
        return h.merge(self.products, on="SKU_ID", how="left")

    def bought_skus(self, retailer_id: str) -> set[str]:
        return set(self.history[self.history.Retailer_ID == retailer_id].SKU_ID)


@lru_cache(maxsize=1)
def load_repo(path: str | None = None) -> Repo:
    p = path or WORKBOOK
    xl = pd.ExcelFile(p)
    return Repo(
        retailers=xl.parse("Retailer_Master"),
        products=xl.parse("Product_Master"),
        history=xl.parse("Purchase_History"),
        inventory=xl.parse("Distributor_Inventory"),
        # Preferences duplicates Preferred_Language; drop to avoid merge collisions.
        prefs=xl.parse("Retailer_Preferences").drop(columns=["Preferred_Language"]),
        scenarios=xl.parse("Call_Scenarios"),
    )
