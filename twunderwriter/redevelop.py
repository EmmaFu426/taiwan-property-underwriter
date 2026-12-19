"""Redevelopment (都更／危老改建) from the owner's side: buy an old flat, wait for the rebuild,
receive a new flat (and parking) in exchange, then sell it.

Annual periods, NT$. The old flat's loan is interest-only while waiting.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional

from .engine import irr, npv
from .rules import gains_tax


@dataclass
class Redev:
    price: float                    # old flat, total price
    acq_costs: float = 0.02
    ltv: float = 0.5                # loan on the old flat
    rate: float = 0.025
    wait: int = 6                   # years from purchase to the new flat's completion
    hold_cost: float = 0.0          # NT$/year while waiting: taxes, temporary rent etc.
    rent_subsidy: float = 0.0       # NT$/year received from the developer while waiting
    old_rent: float = 0.0           # NT$/year rent collected before demolition
    rent_years: int = 0             # years the old flat can still be let
    new_ping: float = 30.0          # new flat received (坪, incl. common parts, excl. parking)
    new_ppp: float = 1_000_000.0    # sale price of the new flat, NT$/坪
    parking: int = 0                # parking spaces received
    parking_price: float = 0.0      # NT$ each
    cash_top_up: float = 0.0        # NT$ paid to the developer to receive more area
    selling_costs: float = 0.03
    owner: str = "individual"
    target: float = 0.06


@dataclass
class RedevResult:
    new_value: float
    equity: float
    total_cost: float
    interest: float
    waiting_cost: float
    sale_net: float
    tax: float
    profit: float
    irr: Optional[float]
    cfs: list


def run(r: Redev) -> RedevResult:
    cost = r.price * (1 + r.acq_costs)
    loan = r.price * r.ltv
    equity = cost - loan
    cfs = [-equity]
    interest = waiting = 0.0
    for y in range(1, r.wait + 1):
        i = loan * r.rate
        inc = (r.old_rent if y <= r.rent_years else 0.0) + (r.rent_subsidy if y > r.rent_years else 0.0)
        cf = inc - r.hold_cost - i - (r.cash_top_up if y == 1 else 0.0)
        interest += i
        waiting += r.hold_cost - inc
        cfs.append(cf)
    value = r.new_ping * r.new_ppp + r.parking * r.parking_price
    sale_net = value * (1 - r.selling_costs)
    tax = gains_tax(sale_net, cost + r.cash_top_up, max(r.wait, 1), r.owner)
    if r.wait == 0:
        cfs.append(0.0)
    cfs[-1] += sale_net - tax - loan
    return RedevResult(new_value=value, equity=equity + r.cash_top_up, total_cost=cost + r.cash_top_up,
                       interest=interest, waiting_cost=waiting, sale_net=sale_net, tax=tax,
                       profit=sum(cfs), irr=irr(cfs), cfs=cfs)


def breakeven_ppp(r: Redev, target: Optional[float] = None) -> Optional[float]:
    """New-flat price per 坪 at which the deal breaks even (target=None: profit 0)
    or reaches the target annual return."""
    def gap(ppp: float) -> float:
        res = run(replace(r, new_ppp=ppp))
        if target is None:
            return res.profit
        return -1.0 if res.irr is None else res.irr - target

    lo, hi = 0.0, max(r.new_ppp, 1.0) * 10
    if gap(hi) < 0:
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        if gap(mid) < 0:
            lo = mid
        else:
            hi = mid
    return hi
