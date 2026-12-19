"""Underwriting engine: NOI, financing, cash flows, capital-gains tax and returns.

Annual periods, before income tax on rent. Amounts in NT$.

Exit value — two ways:
  * growth (default): today's market value of the property (comparable sales median ×
    area) grown at an annual rate. Overpaying today is not recovered at exit.
  * yield: next year's NOI divided by an exit yield, as in institutional models.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Optional

from .rules import gains_tax, qingan_rate


@dataclass
class Property:
    ping: float                    # area (坪), title area incl. common parts, excl. parking
    rent_month: float              # NT$/month, whole property, year 1
    holding_tax: float             # NT$/year (housing tax + land value tax)
    insurance: float               # NT$/year
    mgmt_fee_month: float = 0.0    # NT$/month building management fee paid by the owner
    market_value: Optional[float] = None   # comparable median × area, for the growth exit


@dataclass
class Scenario:
    price: float
    acq_costs: float = 0.02
    target_irr: float = 0.04
    hold: int = 10
    ltv: float = 0.70
    rate: float = 0.025
    term: int = 30
    rent_growth: float = 0.01
    opex_inflation: float = 0.015
    vacancy: float = 0.05          # empty months + letting fees
    maintenance: float = 0.05      # % of rent
    agency_fee: float = 0.0        # property-management fee, % of collected rent
    exit_mode: str = "growth"      # growth | yield
    price_growth: float = 0.01
    exit_yield: float = 0.02
    selling_costs: float = 0.03
    owner: str = "individual"      # individual | company | none (capital-gains tax)
    capex: float = 0.0             # NT$, refurbishment in year 1
    bank_grace: int = 0            # interest-only years on the bank loan
    qingan_cap: float = 0.0        # 新青安 part of the loan (0 = not used); the rest is a bank loan
    qingan_grace: int = 0
    qingan_term: int = 40


@dataclass
class YearRow:
    year: int
    gpr: float
    vacancy: float
    egi: float
    opex: float
    noi: float
    debt_service: float = 0.0
    capex: float = 0.0
    cf_equity: float = 0.0


@dataclass
class Result:
    rows: list[YearRow]
    loan: float
    debt_service: float
    total_cost: float
    equity: float
    exit_value: float
    exit_tax: float
    loan_balance_exit: float
    gross_yield: float
    net_initial_yield: float
    dscr: Optional[float]
    cash_on_cash: float
    unlevered_irr: Optional[float]
    levered_irr: Optional[float]
    equity_multiple: float
    npv: float
    levered_cf: list[float] = field(default_factory=list)
    loan_qingan: float = 0.0
    monthly_by_year: list[float] = field(default_factory=list)   # monthly payment in each loan year
    interest_by_year: list[float] = field(default_factory=list)
    balance_by_year: list[float] = field(default_factory=list)   # loan left at each year end
    value_by_year: list[float] = field(default_factory=list)     # estimated market value at each year end
    selling_costs: float = 0.0


def pmt(rate: float, n: int, pv: float) -> float:
    if rate == 0:
        return pv / n
    return pv * rate / (1 - (1 + rate) ** -n)


def loan_balance(loan: float, rate: float, payment: float, t: int) -> float:
    if rate == 0:
        return max(0.0, loan - payment * t)
    return max(0.0, loan * (1 + rate) ** t - payment * ((1 + rate) ** t - 1) / rate)


def schedule_detail(amount: float, rate_for_year, term: int, grace: int, years: int) -> dict:
    """Monthly amortisation with interest-only years and a rate that can change each year
    (Taiwan mortgages are floating; payments are reset when the rate or phase changes).
    Lists by loan year 1..years: paid, interest, balance at year end, monthly payment."""
    bal = amount
    out = {"paid": [], "interest": [], "balance": [], "monthly": []}
    for y in range(1, years + 1):
        r = rate_for_year(y) / 12
        months_left = (term - y + 1) * 12
        if bal <= 0 or months_left <= 0:
            for k in out:
                out[k].append(0.0 if k != "balance" else max(bal, 0.0))
            continue
        if y <= grace:
            pay = bal * r
        else:
            pay = bal / months_left if r == 0 else bal * r / (1 - (1 + r) ** -months_left)
        paid = interest_y = 0.0
        for _ in range(12):
            interest = bal * r
            principal = 0.0 if y <= grace else min(bal, pay - interest)
            bal -= principal
            paid += interest + principal
            interest_y += interest
        out["paid"].append(paid)
        out["interest"].append(interest_y)
        out["balance"].append(max(bal, 0.0))
        out["monthly"].append(pay)
    return out


def schedule(amount: float, rate_for_year, term: int, grace: int, years: int):
    """(annual payments, balance after `years`, monthly payment by year)."""
    d = schedule_detail(amount, rate_for_year, term, grace, years)
    return d["paid"], (d["balance"][-1] if d["balance"] else amount), d["monthly"]


def npv(rate: float, cfs: list[float]) -> float:
    return sum(c / (1 + rate) ** t for t, c in enumerate(cfs))


def irr(cfs: list[float]) -> Optional[float]:
    lo, hi = -0.99, 1.0
    flo, fhi = npv(lo, cfs), npv(hi, cfs)
    if flo * fhi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = npv(mid, cfs)
        if abs(fm) < 1e-6:
            return mid
        if flo * fm < 0:
            hi = mid
        else:
            lo, flo = mid, fm
    return (lo + hi) / 2


def run(p: Property, s: Scenario, start_year: int = 2027) -> Result:
    rows: list[YearRow] = []
    fixed0 = p.holding_tax + p.insurance + p.mgmt_fee_month * 12
    for t in range(1, s.hold + 2):
        gpr = p.rent_month * 12 * (1 + s.rent_growth) ** (t - 1)
        egi = gpr * (1 - s.vacancy)
        opex = fixed0 * (1 + s.opex_inflation) ** (t - 1) + egi * (s.maintenance + s.agency_fee)
        rows.append(YearRow(start_year + t - 1, gpr, s.vacancy, egi, opex, egi - opex))

    loan = s.price * s.ltv
    q_amt = min(s.qingan_cap, loan) if s.qingan_cap else 0.0
    bank = loan - q_amt
    yrs = max(s.hold, 1)
    zero = {"paid": [0.0] * yrs, "interest": [0.0] * yrs, "balance": [0.0] * yrs, "monthly": [0.0] * yrs}
    bd = schedule_detail(bank, lambda y: s.rate, s.term, s.bank_grace, yrs) if bank else zero
    qd = schedule_detail(q_amt, qingan_rate, s.qingan_term, s.qingan_grace, yrs) if q_amt else zero
    add = lambda k: [a + b for a, b in zip(bd[k], qd[k])]  # noqa: E731
    ds_by_year, monthly_by_year = add("paid"), add("monthly")
    interest_by_year, balance_by_year = add("interest"), add("balance")
    b_bal, q_bal = bd["balance"][-1], qd["balance"][-1]
    ds = ds_by_year[0]
    cost = s.price * (1 + s.acq_costs)
    equity = cost - loan
    base = p.market_value if p.market_value else s.price
    if s.exit_mode == "yield":
        value_by_year = [rows[t].noi / s.exit_yield for t in range(1, s.hold + 1)]
    else:
        value_by_year = [base * (1 + s.price_growth) ** t for t in range(1, s.hold + 1)]
    exit_value = value_by_year[-1]
    sale_net = exit_value * (1 - s.selling_costs)
    tax = gains_tax(sale_net, cost + s.capex, s.hold, s.owner)
    bal = b_bal + q_bal

    lev, unl = [-equity], [-cost]
    for t in range(1, s.hold + 1):
        r = rows[t - 1]
        r.debt_service = ds_by_year[t - 1]
        r.capex = s.capex if t == 1 else 0.0
        last = t == s.hold
        r.cf_equity = r.noi - r.debt_service - r.capex + (sale_net - tax - bal if last else 0.0)
        lev.append(r.cf_equity)
        unl.append(r.noi - r.capex + (sale_net - tax if last else 0.0))

    r1 = rows[0]
    return Result(
        rows=rows[: s.hold], loan=loan, debt_service=ds, total_cost=cost, equity=equity,
        exit_value=exit_value, exit_tax=tax, loan_balance_exit=bal,
        gross_yield=r1.gpr / s.price, net_initial_yield=r1.noi / cost,
        dscr=(r1.noi / ds) if ds else None,
        cash_on_cash=(r1.noi - ds - s.capex) / equity if equity else 0.0,
        unlevered_irr=irr(unl), levered_irr=irr(lev),
        equity_multiple=(sum(lev[1:]) / equity) if equity else 0.0,
        npv=npv(s.target_irr, lev), levered_cf=lev,
        loan_qingan=q_amt, monthly_by_year=monthly_by_year,
        interest_by_year=interest_by_year, balance_by_year=balance_by_year, value_by_year=value_by_year,
        selling_costs=exit_value * s.selling_costs,
    )


def _at_price(s: Scenario, price: float, ltv_for_price=None, scenario_for=None) -> Scenario:
    if scenario_for:
        return scenario_for(price)
    return replace(s, price=price, ltv=ltv_for_price(price) if ltv_for_price else s.ltv)


def max_price_for_target(p: Property, s: Scenario, ltv_for_price=None, scenario_for=None) -> Optional[float]:
    """Highest price at which levered IRR still reaches the target.
    ltv_for_price(price) can lower the loan as the price crosses a legal threshold;
    scenario_for(price) can change anything else (e.g. 新青安 stops above its price cap)."""
    def gap(price: float) -> float:
        sc = _at_price(s, price, ltv_for_price, scenario_for)
        r = run(p, sc).levered_irr
        return -1.0 if r is None else r - s.target_irr

    ref = p.market_value or s.price
    lo, hi = ref * 0.2, ref * 3.0
    if gap(lo) < 0:
        return None
    if gap(hi) > 0:
        return hi
    for _ in range(60):
        mid = (lo + hi) / 2
        if gap(mid) > 0:
            lo = mid
        else:
            hi = mid
    return lo


def sensitivity(p: Property, s: Scenario, prices: list[float], growths: list[float], ltv_for_price=None,
                scenario_for=None):
    """Levered IRR grid: rows = prices, columns = annual price growth (or exit yields in yield mode)."""
    out = []
    for pr in prices:
        base = _at_price(s, pr, ltv_for_price, scenario_for)
        row = []
        for g in growths:
            sc = replace(base, **({"exit_yield": g} if s.exit_mode == "yield" else {"price_growth": g}))
            row.append(run(p, sc).levered_irr)
        out.append(row)
    return out


# ---------------------------------------------------------------- plain-language answers
def payback_years(p: Property, s: Scenario, max_years: int = 40) -> tuple[Optional[int], Optional[int]]:
    """Years until the cash put in comes back.
    with_sale: first year in which selling at year end returns at least what was put in
               (all rent, costs, loan payments, sale proceeds after tax and loan payoff).
    cash_only: first year in which the rent left after costs and loan payments alone adds up
               to the cash put in, without selling."""
    with_sale = None
    for k in range(1, max_years + 1):
        if sum(run(p, replace(s, hold=k)).levered_cf) >= 0:
            with_sale = k
            break
    long = run(p, replace(s, hold=max_years))
    cum, cash_only = 0.0, None
    for r in long.rows:
        cum += r.noi - r.debt_service - r.capex
        if cum >= long.equity:
            cash_only = r.year - long.rows[0].year + 1
            break
    return with_sale, cash_only


def breakeven_rent_month(p: Property, s: Scenario) -> float:
    """Monthly rent (whole property, year 1) at which rent covers costs and the loan payment."""
    ds = run(p, s).debt_service
    fixed = p.holding_tax + p.insurance + p.mgmt_fee_month * 12
    k = 12 * (1 - s.vacancy) * (1 - s.maintenance - s.agency_fee)
    return (fixed + ds) / k if k > 0 else float("nan")


def rent_for_target(p: Property, s: Scenario) -> Optional[float]:
    """Monthly rent (year 1) needed for the levered return to reach the target."""
    def gap(rent: float) -> float:
        r = run(replace(p, rent_month=rent), s).levered_irr
        return -1.0 if r is None else r - s.target_irr

    lo, hi = 0.0, max(p.rent_month, 1.0) * 20
    if gap(hi) < 0:
        return None
    if gap(lo) > 0:
        return lo
    for _ in range(60):
        mid = (lo + hi) / 2
        if gap(mid) < 0:
            lo = mid
        else:
            hi = mid
    return hi
