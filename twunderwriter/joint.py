"""Urban renewal by joint development (都更協議合建), from the developer's side.

The landowners contribute the land; the developer pays for the design, the rebuild and the
owners' temporary rent, and the new flats and parking are split between them in agreed shares.
This module follows a working developer's feasibility sheet step by step:

  1. floor areas: base FAR, bonuses, stair halls, plant rooms, roof structures, basement,
     balconies → total built area (for the construction cost) and saleable area (for sales);
  2. the developer's sales: its share of the saleable area and of the parking;
  3. costs: construction, sales and management fees, taxes, design, pre-construction work,
     warranty, loan interest, the owners' rent subsidy and moving allowance;
  4. profit, margins, the developer's own cash and the sales rate at which it is repaid;
  5. how much each owner receives per 坪 of land, and the cash needed in each phase.

Amounts are in 萬元 (NT$10,000) and areas in 坪, as in the sheet.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

M2_TO_PING = 0.3025


@dataclass
class Joint:
    # site and zoning
    site_m2: float = 1000.0
    coverage: float = 0.45               # 建蔽率
    far: float = 2.25                    # 容積率
    floors_below: int = 3                # 地下層數
    excavation: float = 0.725            # 開挖率 of the site
    roof_floors: int = 3                 # 屋突層數 (roof structures: 35 % of the site ÷ 8 per floor)
    # bonus floor area, as shares of the base
    bonus_renewal: float = 0.5           # 都更容積獎勵 (capped by the rules)
    bonus_disaster: float = 0.3          # 防災型都更獎勵
    bonus_seasand_ping: float = 0.0      # 海砂屋容積獎勵 (坪)
    # area factors
    lobby: float = 0.05                  # 梯廳, on base + bonuses
    plant: float = 0.15                  # 機房, on base + renewal + disaster bonus
    balcony: float = 0.10                # 陽台, on the areas above
    ground_common: float = 0.25          # 一層公設, share of the ground-floor footprint
    ping_per_car: float = 11.32          # basement area per parking space (坪)
    cars: int = 40                       # parking spaces (legal + extra)
    # split with the landowners
    dev_share: float = 0.45              # developer's share of the flats
    dev_car_share: float = 0.5           # developer's share of the parking
    # prices (萬元)
    house_ppp: float = 100.0             # flats, per 坪
    car_price: float = 250.0             # per parking space
    # costs (萬元 unless stated)
    land_cost: float = 0.0               # land or floor area the developer buys
    build_ppp: float = 30.0              # construction, per 坪 of total built area
    new_units: int = 40                  # new flats (gas connection, cadastral work)
    gas_per_unit: float = 9.75
    cadastral_per_unit: float = 2.0
    sales_fee: float = 0.06              # advertising and agents, share of the developer's sales
    mgmt_fee: float = 0.04               # management, share of sales
    building_fund: float = 95.0          # 公寓大廈基金
    tax_rate: float = 0.01               # taxes, share of sales
    trust_fee: float = 150.0             # 信託費
    design_fee: float = 2000.0
    planning_fee: float = 1000.0         # renewal planning, valuation, scriveners
    survey_fee: float = 131.5            # 鄰房鑑定, boundary survey, boreholes
    structure_fee: float = 100.0         # 結構鑑定
    demolition_ppp: float = 1.0          # per 坪 of the existing buildings
    warranty_rate: float = 0.012         # 5-year warranty, share of construction cost
    property_mgmt: float = 186.0         # 物業代管 (6 months)
    # existing buildings and owners
    old_ping: float = 400.0              # existing buildings' registered area (坪)
    households: int = 12                 # households that move out
    moving_per_household: float = 5.0    # 搬遷補償 per household
    rent_per_ping_month: float = 0.1     # rent subsidy, per 坪 a month (0.1 萬 = NT$1,000)
    rent_months: int = 48
    integration_fee: float = 0.0         # 開發整合費
    # financing
    build_loan: float = 0.7              # share of construction financed
    rate: float = 0.035
    build_months: int = 48
    working_capital: float = 0.0         # 週轉金 borrowed (萬元)
    wc_extra_months: int = 36            # the working-capital loan runs this much longer
    # sales during construction
    buyer_deposit: float = 0.3           # share a pre-sale buyer pays before completion
    years: float = 3.5                   # project years, for the yearly return


@dataclass
class Areas:
    site_ping: float
    base: float
    renewal: float
    disaster: float
    seasand: float
    lobby: float
    plant: float
    roof: float
    excavation: float
    parking: float
    basement_common: float
    ground_common: float
    built: float                          # 樓地板面積: total built area, for construction cost
    balcony: float
    saleable: float                       # 房屋產權總面積
    common_ratio: float                   # 公設比
    house_per_land: float                 # saleable ping per ping of land
    owner_per_land: float                 # what an owner receives per ping of land


@dataclass
class JointResult:
    areas: Areas
    dev_houses: float                     # 坪 the developer sells
    dev_cars: float
    house_sales: float
    car_sales: float
    sales: float                          # developer's total sales
    project_sales: float                  # all flats and parking at these prices
    costs: dict = field(default_factory=dict)
    total_cost: float = 0.0
    loans: float = 0.0
    own_cash: float = 0.0
    profit: float = 0.0
    margin_on_sales: float = 0.0
    margin_on_cost: float = 0.0
    return_on_cash: float = 0.0
    breakeven_sales_rate: float = 0.0     # own cash ÷ sales (本利平衡點銷售率)
    costs_detail: dict = field(default_factory=dict)


def areas(j: Joint) -> Areas:
    s = j.site_m2 * M2_TO_PING
    base = s * j.far
    ren = base * j.bonus_renewal
    dis = base * j.bonus_disaster
    sea = j.bonus_seasand_ping
    lobby = (base + ren + dis + sea) * j.lobby
    plant = (base + ren + dis) * j.plant
    roof = s * 0.35 / 8 * j.roof_floors
    exc = s * j.floors_below * j.excavation
    park = j.ping_per_car * j.cars
    b_common = exc - park
    g_common = s * j.coverage * j.ground_common
    built = base + ren + dis + sea + lobby + plant + roof + exc
    balcony = (base + ren + dis + sea + lobby + plant) * j.balcony
    saleable = base + ren + dis + sea + lobby + plant + roof + b_common + g_common + balcony
    common = 1 - (base + ren + dis - sea + balcony) / saleable if saleable else 0.0
    per_land = saleable / s if s else 0.0
    return Areas(s, base, ren, dis, sea, lobby, plant, roof, exc, park, b_common, g_common, built, balcony,
                 saleable, common, per_land, (1 - j.dev_share) * per_land)


def run(j: Joint) -> JointResult:
    a = areas(j)
    dev_houses = a.saleable * j.dev_share
    dev_cars = j.cars * j.dev_car_share
    house_sales = dev_houses * j.house_ppp
    car_sales = dev_cars * j.car_price
    sales = house_sales + car_sales

    construction = a.built * j.build_ppp
    gas = j.new_units * j.gas_per_unit
    demolition = j.old_ping * j.demolition_ppp
    cadastral = j.new_units * j.cadastral_per_unit
    build_interest = construction * j.build_loan * j.build_months * j.rate / 12 / 2
    wc_interest = j.working_capital * (j.build_months + j.wc_extra_months) * j.rate / 12 / 3
    rent = j.old_ping * j.rent_per_ping_month * j.rent_months
    moving = j.households * j.moving_per_household
    hard = j.land_cost + construction + gas
    costs = {
        "land": j.land_cost,
        "construction": construction,
        "gas": gas,
        "sales_fee": sales * j.sales_fee,
        "management": sales * j.mgmt_fee + j.building_fund,
        "taxes": sales * j.tax_rate + j.trust_fee,
        "design": j.design_fee,
        "planning": j.planning_fee,
        "pre_construction": demolition + cadastral + j.survey_fee + j.structure_fee,
        "warranty": hard * j.warranty_rate + j.property_mgmt,
        "interest": build_interest + wc_interest,
        "rent_moving": rent + moving + j.integration_fee,
    }
    total = sum(costs.values())
    loans = construction * j.build_loan + j.working_capital
    own = total - loans
    profit = sales - total
    r = JointResult(a, dev_houses, dev_cars, house_sales, car_sales, sales,
                    a.saleable * j.house_ppp + j.cars * j.car_price, costs, total, loans, own, profit,
                    profit / sales if sales else 0.0, profit / total if total else 0.0,
                    profit / own if own > 0 else 0.0, own / sales if sales else 0.0)
    r.costs_detail = {"demolition": demolition, "cadastral": cadastral, "rent": rent, "moving": moving,
                      "build_interest": build_interest, "wc_interest": wc_interest}
    return r


def presale_table(j: Joint, r: JointResult, rates=(0.0, 0.2, 0.4, 0.5, 0.6, 0.8)) -> list[dict]:
    """Return on own cash when part of the flats is pre-sold and buyers pay a deposit before completion."""
    out = []
    for rate in rates:
        deposits = r.sales * rate * j.buyer_deposit
        own = r.own_cash - deposits
        roc = r.profit / own if own > 0 else None
        out.append({"rate": rate, "deposits": deposits, "own": own, "return": roc,
                    "yearly": roc / j.years if roc is not None else None})
    return out


def phases(j: Joint, r: JointResult, own_share: float | None = None) -> list[dict]:
    """Cash the developer pays itself in each phase (預估金額期別表): amount × share billed in
    that phase × share paid from own cash (the rest is financed)."""
    c, d = r.costs, r.costs_detail
    o = 1 - j.build_loan if own_share is None else own_share
    tax_misc = c["taxes"] - j.trust_fee
    mgmt = c["management"] - j.building_fund
    rows = [
        # phase, item, amount, billed, own
        (1, "design", j.design_fee, 0.25, 1), (1, "planning", j.planning_fee, 0.30, 1),
        (1, "structure", j.structure_fee, 1, 1),
        (2, "design", j.design_fee, 0.65, o), (2, "planning", j.planning_fee, 0.50, o),
        (2, "survey", j.survey_fee, 1, o), (2, "sales_fee", c["sales_fee"], 0.70, o),
        (2, "tax_misc", tax_misc, 0.30, 1), (2, "trust", j.trust_fee, 0.20, o),
        (2, "demolition", d["demolition"], 1, o), (2, "integration", j.integration_fee, 1, o),
        (2, "moving", d["moving"], 1, o),
        (3, "design", j.design_fee, 0.10, o), (3, "planning", j.planning_fee, 0.15, o),
        (3, "construction", c["construction"], 0.90, o), (3, "cadastral", d["cadastral"], 1, o),
        (3, "management", mgmt, 1, o), (3, "tax_misc", tax_misc, 0.30, 1), (3, "gas", c["gas"], 1, o),
        (3, "fund", j.building_fund, 1, o), (3, "trust", j.trust_fee, 0.80, o), (3, "rent", d["rent"], 0.90, o),
        (3, "interest", c["interest"], 0.65, 1),
        (4, "planning", j.planning_fee, 0.05, 1), (4, "construction", c["construction"], 0.10, 1),
        (4, "sales_fee", c["sales_fee"], 0.30, 1), (4, "tax_misc", tax_misc, 0.40, 1),
        (4, "rent", d["rent"], 0.10, 1), (4, "interest", c["interest"], 0.35, 1),
        (4, "property_mgmt", j.property_mgmt, 1, 1), (4, "warranty", c["warranty"] - j.property_mgmt, 1, 1),
    ]
    out = [{"phase": p, "item": i, "amount": amt, "billed": b, "own": ow, "pay": amt * b * ow}
           for p, i, amt, b, ow in rows]
    phase1 = sum(x["pay"] for x in out if x["phase"] == 1)
    out.insert(3, {"phase": 2, "item": "refund", "amount": phase1, "billed": 1, "own": -(1 - o),
                   "pay": -phase1 * (1 - o)})          # phase-1 costs refunded once the loan starts
    return out


def owner_allocation(j: Joint, r: JointResult, land_pings: list[float]) -> list[dict]:
    """Flats and parking an owner receives for their land share (坪), and their value."""
    total_land = r.areas.site_ping
    owner_cars = j.cars * (1 - j.dev_car_share)
    out = []
    for lp in land_pings:
        house = lp * r.areas.owner_per_land
        cars = lp / total_land * owner_cars if total_land else 0.0
        out.append({"land": lp, "house": house, "house_value": house * j.house_ppp,
                    "cars": cars, "car_value": cars * j.car_price,
                    "total": house * j.house_ppp + cars * j.car_price})
    return out


def breakeven_ppp(j: Joint, margin: float = 0.0) -> float | None:
    """Flat price per 坪 at which the developer's margin on sales reaches `margin`."""
    lo, hi = 0.0, max(j.house_ppp, 1.0) * 10
    f = lambda v: run(replace(j, house_ppp=v)).margin_on_sales - margin  # noqa: E731
    if f(hi) < 0:
        return None
    for _ in range(80):
        mid = (lo + hi) / 2
        if f(mid) < 0:
            lo = mid
        else:
            hi = mid
    return hi


# Bonus floor-area items (都市更新容積獎勵), shares of the base floor area. Central-government and
# Taipei City items; the total is capped (預設 50 %, as in the sheet).
BONUS_ITEMS = [
    ("中央", "#6 建築物結構安全條件", 0.08),
    ("中央", "#10 候選綠建築證書（銀級）", 0.06),
    ("中央", "#11 候選智慧建築證書（銀級）", 0.06),
    ("中央", "#12 無障礙環境設計", 0.03),
    ("中央", "#13 耐震設計", 0.06),
    ("中央", "#14 時程獎勵", 0.035),
    ("中央", "#15 規模獎勵", 0.05),
    ("臺北市", "建築規劃設計", 0.03),
    ("臺北市", "雨水回收系統", 0.01),
    ("臺北市", "退縮人行道", 0.18),
    ("臺北市", "都更新技術應用（電動車位）", 0.01),
    ("臺北市", "符合審議原則", 0.03),
]
