"""Land development feasibility for a developer (建商土地開發), by the residual method:

    land price you can pay = sales of the finished project − construction − soft costs
                             − selling costs and taxes − interest − the developer's profit

Annual cash flows from the land purchase (year 0) to completion, when the remaining
sale proceeds come in and the loans are repaid. Before income tax. NT$.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional

from .engine import irr


@dataclass
class Project:
    site_ping: float                  # land area (坪)
    land_ppp: float                   # land price asked, NT$ per 坪 of land
    far: float = 2.25                 # 容積率 (2.25 = 225 %)
    bonus: float = 0.0                # bonus floor area (都更, 危老, TOD…), share of the base
    sale_ratio: float = 1.65          # saleable area ÷ floor area counted in the FAR (銷坪比)
    gfa_ratio: float = 1.9            # total built area incl. basement ÷ floor area counted in the FAR
    sale_ppp: float = 1_000_000.0     # pre-sale price, NT$ per saleable 坪 (excl. parking)
    parking: int = 0                  # parking spaces to sell
    parking_price: float = 2_000_000.0
    build_ppp: float = 250_000.0      # construction cost, NT$ per 坪 of total built area
    soft: float = 0.10                # design, supervision, fees, management: share of construction
    selling: float = 0.08             # advertising, agents and taxes on sales: share of sales
    land_costs: float = 0.03          # fees and taxes on the land purchase: share of the land price
    permit_years: int = 1             # land purchase → construction start
    build_years: int = 3
    presale_cash: float = 0.10        # share of sales collected before completion
    land_ltv: float = 0.6
    build_ltv: float = 0.6            # share of construction and soft costs paid by the construction loan
    rate: float = 0.03
    margin: float = 0.15              # profit the developer wants, share of sales


@dataclass
class DevResult:
    floor_area: float                 # 容積樓地板 (坪)
    saleable: float                   # 銷售坪數 (坪)
    built: float                      # 總樓地板 (坪)
    land: float
    revenue: float
    construction: float
    soft: float
    selling: float
    interest: float
    land_costs: float
    profit: float
    margin: float
    equity_peak: float
    irr: Optional[float]
    cfs: list


def run(p: Project) -> DevResult:
    floor_area = p.site_ping * p.far * (1 + p.bonus)
    saleable = floor_area * p.sale_ratio
    built = floor_area * p.gfa_ratio
    land = p.site_ping * p.land_ppp
    revenue = saleable * p.sale_ppp + p.parking * p.parking_price
    construction = built * p.build_ppp
    soft = construction * p.soft
    land_fees = land * p.land_costs

    years = p.permit_years + p.build_years
    land_loan = land * p.land_ltv
    cfs = [-(land + land_fees) + land_loan]
    build_bal = interest = 0.0
    for y in range(1, years + 1):
        building = y > p.permit_years
        spend = (construction / p.build_years + soft * 0.7 / p.build_years) if building else soft * 0.3 / p.permit_years
        draw = spend * p.build_ltv if building else 0.0
        i = (land_loan + build_bal + draw / 2) * p.rate
        build_bal += draw
        cash_in = revenue * p.presale_cash / p.build_years if building else 0.0
        cf = cash_in * (1 - p.selling) - (spend - draw) - i
        if y == years:
            rest = revenue * (1 - p.presale_cash)
            cf += rest * (1 - p.selling) - land_loan - build_bal
        interest += i
        cfs.append(cf)
    profit = sum(cfs)
    # Peak cash the developer has in at any time.
    run_, peak = 0.0, 0.0
    for c in cfs:
        run_ += c
        peak = min(peak, run_)
    return DevResult(floor_area, saleable, built, land, revenue, construction, soft, revenue * p.selling,
                     interest, land_fees, profit, profit / revenue if revenue else 0.0, -peak, irr(cfs), cfs)


def _solve(f, lo: float, hi: float) -> Optional[float]:
    """Root of an increasing function f on [lo, hi]."""
    if f(lo) > 0 or f(hi) < 0:
        return None
    for _ in range(80):
        mid = (lo + hi) / 2
        if f(mid) < 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def max_land_ppp(p: Project, margin: Optional[float] = None) -> Optional[float]:
    """Highest land price per 坪 that still leaves the target margin (residual land value)."""
    m = p.margin if margin is None else margin
    f = lambda v: -(run(replace(p, land_ppp=v)).margin - m)  # noqa: E731  (increasing in v)
    return _solve(f, 0.0, max(p.sale_ppp, 1.0) * 20)


def breakeven_sale_ppp(p: Project, margin: float = 0.0) -> Optional[float]:
    """Pre-sale price per 坪 at which the project makes the given margin (0 = no profit)."""
    f = lambda v: run(replace(p, sale_ppp=v)).margin - margin  # noqa: E731
    return _solve(f, 1.0, max(p.sale_ppp, 1.0) * 10)
