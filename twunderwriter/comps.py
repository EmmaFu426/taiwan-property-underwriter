"""Comparable sales and leases for one property.

Without coordinates in the open data, closeness is defined by the address:
same building (same entrance) → same road → same district. Each level is used
only if it has enough records.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .address import TwAddress, road_key

MIN_N = 8                 # records needed before a level is trusted
LEVELS = ("building", "lane", "road", "district")
MAX_AGE_YEARS = 3        # older deals filed late are dropped

# Which record classes count as comparable to each asset choice.
CLASS_GROUPS = {
    "studio": {"studio", "highrise", "midrise"},
    "walkup": {"walkup"},
    "midrise": {"midrise", "highrise"},
    "highrise": {"highrise", "midrise"},
    "house": {"house"},
    "shop": {"shop"},
    "office": {"office"},
}


@dataclass
class Comps:
    level: str                         # building / road / district / none
    records: pd.DataFrame              # the records used
    value_col: str
    counts: dict = field(default_factory=dict)

    @property
    def n(self) -> int:
        return len(self.records)

    def median(self) -> float | None:
        return float(self.records[self.value_col].median()) if self.n else None

    def quartiles(self) -> tuple[float, float] | None:
        if not self.n:
            return None
        q = self.records[self.value_col].quantile([0.25, 0.75])
        return float(q.iloc[0]), float(q.iloc[1])

    def last_12m(self) -> tuple[float | None, int]:
        if not self.n or self.records["date"].isna().all():
            return None, 0
        end = self.records["date"].max()
        r = self.records[self.records["date"] > end - pd.DateOffset(months=12)]
        return (float(r[self.value_col].median()) if len(r) else None), len(r)


def _trim(df: pd.DataFrame, col: str, p: float = 0.05) -> pd.DataFrame:
    if len(df) < 20:
        return df
    lo, hi = df[col].quantile([p, 1 - p])
    return df[(df[col] >= lo) & (df[col] <= hi)]


def select(df: pd.DataFrame, a: TwAddress, asset: str, value_col: str,
           size_ping: float | None = None, exclude_special: bool = True, level: str = "auto") -> Comps:
    """level='auto' takes the closest level with at least MIN_N records:
    same building → same lane (巷) → same road → same district.
    The size band is applied only at district level: close by, location matters more than size."""
    if df is None or df.empty:
        return Comps("none", pd.DataFrame(), value_col)
    d = df
    if exclude_special and "special" in d:
        d = d[~d["special"]]
    if "parking_unpriced" in d:
        d = d[~d["parking_unpriced"]]          # price includes a parking space we cannot take out
    d = d[d["class"].isin(CLASS_GROUPS.get(asset, {asset}))]
    d = d[np.isfinite(d[value_col]) & (d[value_col] > 0)]
    if "date" in d and d["date"].notna().any():
        d = d[d["date"] >= df["date"].max() - pd.DateOffset(years=MAX_AGE_YEARS)]
    in_district = d[d["district"] == a.district] if a.district else d.iloc[0:0]
    district = in_district
    if size_ping and asset != "house":
        district = in_district[(in_district["ping"] >= size_ping * 0.5) & (in_district["ping"] <= size_ping * 1.8)]
    empty = d.iloc[0:0]
    levels = {
        "building": in_district[in_district["building_key"] == a.building_key] if a.building_key else empty,
        "lane": in_district[in_district["lane_key"] == a.lane_key] if a.lane_key else empty,
        "road": in_district[in_district["road"].map(road_key) == road_key(a.road)] if a.road else empty,
        "district": district,
    }
    counts = {k: len(v) for k, v in levels.items()}
    if level != "auto":
        return Comps(level, _trim(levels[level], value_col).sort_values("date", ascending=False), value_col, counts)
    for lvl in LEVELS:
        if len(levels[lvl]) >= MIN_N:
            return Comps(lvl, _trim(levels[lvl], value_col).sort_values("date", ascending=False), value_col, counts)
    return Comps("district" if len(district) else "none",
                 district.sort_values("date", ascending=False), value_col, counts)


def same_building(df: pd.DataFrame, a: TwAddress) -> pd.DataFrame:
    """Every record at this entrance, whatever its type — what the building itself says."""
    if df is None or df.empty or not a.building_key:
        return pd.DataFrame()
    d = df[(df["building_key"] == a.building_key)]
    if a.district:
        d = d[d["district"] == a.district]
    return d.sort_values("date", ascending=False)


def same_unit(df: pd.DataFrame, a: TwAddress) -> pd.DataFrame:
    """Every record for this very flat (same entrance, floor and sub-number)."""
    if df is None or df.empty or not a.unit_key or "unit_key" not in df:
        return pd.DataFrame()
    d = df[df["unit_key"] == a.unit_key]
    if a.district:
        d = d[d["district"] == a.district]
    return d.sort_values("date", ascending=False)


def building_facts(sales: pd.DataFrame, rents: pd.DataFrame) -> dict:
    """Year built, floors, type and typical unit size, from records at this entrance."""
    both = pd.concat([x for x in (sales, rents) if x is not None and not x.empty], ignore_index=True) \
        if any(x is not None and not x.empty for x in (sales, rents)) else pd.DataFrame()
    if both.empty:
        return {}
    out = {}
    yb = both["year_built"].dropna()
    if len(yb):
        out["year_built"] = int(yb.mode().iloc[0])
    ft = both["floors_total"].dropna()
    if len(ft):
        out["floors"] = int(ft.max())
    if both["type"].astype(str).str.len().gt(0).any():
        out["type"] = both["type"].mode().iloc[0]
        out["class"] = both["class"].mode().iloc[0]
    out["n_records"] = len(both)
    return out
