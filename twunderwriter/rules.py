"""Taiwan rules that move the numbers. Checked December 2026; each value has its source.

Mortgage limits — Central Bank selective credit controls (選擇性信用管制):
  * Second home of an individual: up to 70 % since 2026-09-18 (was 60 % from 2026-03-20,
    50 % from Sept 2024). No grace period. (CBC board meeting 2026-09-17; Liberty Times 2026-09-17)
  * Third home and above, high-price homes, corporate buyers: up to 30 %, no grace period.
    (Commercial Times 2026-09-23)
  * First home: not capped by the controls; banks typically lend 70–80 %.
  * High-price home thresholds: Taipei NT$70m, New Taipei NT$60m, elsewhere NT$40m.
Capital-gains tax on sale — 房地合一稅 2.0 (Income Tax Act art. 14-4, from 2021-07-01),
  for property bought after 2016-01-01:
  * Individuals: ≤2 y 45 %, 2–5 y 35 %, 5–10 y 20 %, >10 y 15 %.
  * Companies: ≤2 y 45 %, 2–5 y 35 %, >5 y 20 %.  (Ministry of Finance Q&A, IRN2_QA.pdf)
Housing tax 2.0 (房屋稅 2.0, levied from May 2025) on the assessed value, not the market price:
  self-use 1–1.2 %; let with rental income declared 1.5–2.4 %; vacant 2–4.8 % (national
  count of homes); business use 3 %. (Commercial Times 2025-11-16)
Transaction costs: deed tax 6 % of the assessed house value, registration 0.1 %, stamp
  duty 0.1 %, scrivener ~NT$20k; agent fees by custom buyer 1–2 %, seller 2–4 % (legal cap 6 %).
新青安 (青年安心成家購屋優惠貸款), version 3.0, applications 2026-08-01 to 2029-07-31
  (Executive Yuan 2026-07-16; CommonWealth 2026-07-16; Money101 2026-08-27):
  * Owner-occupiers only: borrower, spouse and minor children own no home; a self-occupation
    declaration is signed and letting the home out ends the subsidy (MoF audits 2024–25).
  * Loan up to NT$10m (newly-wed within 2 years NT$12m, with minor children NT$15m), 80 % of
    price, 40 years, up to 5 years interest-only.
  * Rate 1.775 % for 3 years, then 1.9 %, 2.025 %, 2.15 %, then back to the unsubsidised 2.275 %.
  * Borrower under 50, age + term ≤ 80, own income ≤ NT$2m a year; house price ≤ NT$35m Taipei,
    NT$25m New Taipei and Hsinchu, NT$20m elsewhere.
Self-use relief in 房地合一稅: owner-occupied ≥ 6 years → 10 % on the gain above NT$4m.
"""
from __future__ import annotations

CHECKED = "2026-12"

LTV_SECOND_HOME = 0.70
LTV_THIRD_PLUS = 0.30
LTV_CORPORATE = 0.30
LTV_HIGH_PRICE = 0.30

HIGH_PRICE = {"臺北市": 70_000_000, "新北市": 60_000_000}
HIGH_PRICE_OTHER = 40_000_000

# Rough annual holding taxes (housing tax + land value tax) as a share of the market price.
# Assessed values are far below market prices, so the effective rate is small. Replace with
# the real tax bills when you have them.
HOLDING_TAX_RATE = {"residential": 0.0010, "commercial": 0.0020}

ACQ_COSTS = 0.020        # buyer agent ~1–1.5 % + deed tax, fees, scrivener
SELLING_COSTS = 0.030    # seller agent 2–4 %; land value increment tax not included


QINGAN_RATES = (0.01775, 0.01775, 0.01775, 0.019, 0.02025, 0.0215)
QINGAN_RATE_AFTER = 0.02275
QINGAN_CAP = {"general": 10_000_000, "newlywed": 12_000_000, "children": 15_000_000}
QINGAN_LTV = 0.80
QINGAN_TERM = 40
QINGAN_MAX_GRACE = 5
QINGAN_PRICE_CAP = {"臺北市": 35_000_000, "新北市": 25_000_000, "新竹縣": 25_000_000, "新竹市": 25_000_000}
QINGAN_PRICE_CAP_OTHER = 20_000_000
QINGAN_MAX_AGE = 50
QINGAN_AGE_PLUS_TERM = 80
QINGAN_MAX_INCOME = 2_000_000


def qingan_rate(year: int) -> float:
    """Subsidised rate in loan year 1, 2, …"""
    return QINGAN_RATES[year - 1] if year <= len(QINGAN_RATES) else QINGAN_RATE_AFTER


def qingan_problems(county: str, price: float, age: int, income: float, owns_home: bool,
                    term: int) -> list[str]:
    """Reasons the buyer cannot get 新青安 (empty list = eligible). Keys for the interface text."""
    out = []
    if owns_home:
        out.append("qa_owns")
    if price > QINGAN_PRICE_CAP.get(county, QINGAN_PRICE_CAP_OTHER):
        out.append("qa_price")
    if age >= QINGAN_MAX_AGE:
        out.append("qa_age")
    if age + term > QINGAN_AGE_PLUS_TERM:
        out.append("qa_age_term")
    if income > QINGAN_MAX_INCOME:
        out.append("qa_income")
    return out


def qingan_price_cap(county: str) -> int:
    return QINGAN_PRICE_CAP.get(county, QINGAN_PRICE_CAP_OTHER)


def high_price_threshold(county: str) -> int:
    return HIGH_PRICE.get(county, HIGH_PRICE_OTHER)


def is_high_price(county: str, price: float, residential: bool) -> bool:
    return residential and price >= high_price_threshold(county)


def gains_tax_rate(hold_years: float, owner: str) -> float:
    """房地合一稅 2.0. owner: 'individual' | 'company' | 'selfuse' | 'none' (no tax modelled)."""
    if owner == "selfuse" and hold_years >= 6:
        return 0.10
    if owner == "selfuse":
        owner = "individual"
    if owner == "none":
        return 0.0
    if hold_years <= 2:
        return 0.45
    if hold_years <= 5:
        return 0.35
    if owner == "company":
        return 0.20
    return 0.20 if hold_years <= 10 else 0.15


def gains_tax(sale_net: float, cost: float, hold_years: float, owner: str) -> float:
    """Tax on (net sale price − purchase cost incl. costs). The land value increment tax
    and its deduction are not modelled, so this slightly overstates the tax."""
    gain = sale_net - cost
    if owner == "selfuse" and hold_years >= 6:
        gain -= 4_000_000                      # self-use exemption
    return max(0.0, gain) * gains_tax_rate(hold_years, owner)


def ltv_cap(buyer: str, county: str, price: float, residential: bool) -> tuple[float | None, str]:
    """Legal ceiling on the loan for this buyer, with the reason. None = no legal cap."""
    if not residential:
        return None, "no_cap_commercial"
    if is_high_price(county, price, residential):
        return LTV_HIGH_PRICE, "high_price"
    return {
        "first": (None, "first_home"),
        "second": (LTV_SECOND_HOME, "second_home"),
        "third": (LTV_THIRD_PLUS, "third_home"),
        "company": (LTV_CORPORATE, "company"),
    }.get(buyer, (None, ""))
