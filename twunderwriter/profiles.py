"""Investor profiles: the inputs that are the investor's own choices, pre-set from
typical Taiwan ranges. Every value stays editable in the app.

Rates: five big banks' new mortgages averaged 2.29–2.33 % in 2026, pulled down by
subsidised first-home loans (CBC monthly data); 2.5–2.8 % is used for investors.
Target returns reflect gross rental yields of roughly 2–3 % in Taipei (realtor surveys
of 實價登錄 data) plus price growth.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    key: str
    buyer: str              # first / second / third / company — drives the legal loan cap
    owner: str              # individual / company — drives the capital-gains tax
    target_irr: float
    hold: int
    ltv: float
    rate: float
    term: int


PROFILES = {
    "second": Profile("second", "second", "individual", 0.04, 10, 0.70, 0.025, 30),
    "first": Profile("first", "first", "individual", 0.04, 10, 0.75, 0.024, 30),
    "third": Profile("third", "third", "individual", 0.045, 10, 0.30, 0.026, 20),
    "company": Profile("company", "company", "company", 0.05, 10, 0.30, 0.026, 20),
    "commercial": Profile("commercial", "commercial", "company", 0.06, 7, 0.50, 0.028, 20),
}

DEFAULT_FOR_ASSET = {"flat": "second", "house": "second", "shop": "commercial", "office": "commercial"}

# Owner-occupier: the "target" is what the down payment would earn if you rented instead
# (e.g. a broad equity ETF); the loan is a first-home loan, optionally 新青安.
HOME = Profile("home", "first", "selfuse", 0.04, 10, 0.80, 0.023, 30)
