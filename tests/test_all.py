"""Tests: address parsing, record cleaning, comparable selection, Taiwan rules, engine, Excel."""
from __future__ import annotations

import io
from dataclasses import replace
from datetime import date

import pandas as pd
import pytest
from openpyxl import load_workbook

from twunderwriter import address as A
from twunderwriter import comps as C
from twunderwriter import engine, lvr, report, rules, sample


# ---------------------------------------------------------------- address
@pytest.mark.parametrize("raw,county,district,road,lane,alley,number,floor", [
    ("臺北市大安區和平東路三段255巷12號5樓", "臺北市", "大安區", "和平東路3段", "255", "", "12", 5),
    ("台北市中山區南京東路二段８８號十二樓", "臺北市", "中山區", "南京東路2段", "", "", "88", 12),
    ("新北市板橋區文化路一段100巷5弄3之1號3樓", "新北市", "板橋區", "文化路1段", "100", "5", "3之1", 3),
    ("高雄市前鎮區中山二路2號", "高雄市", "前鎮區", "中山二路", "", "", "2", None),
    ("新竹縣竹北市光明六路10號", "新竹縣", "竹北市", "光明六路", "", "", "10", None),
])
def test_parse_address(raw, county, district, road, lane, alley, number, floor):
    a = A.parse(raw)
    assert (a.county, a.district, a.road, a.lane, a.alley, a.number, a.floor) == \
        (county, district, road, lane, alley, number, floor)


@pytest.mark.parametrize("typed", [
    "臺北市北投區天母西路117巷32弄6號10樓",
    "台北市北投區天母西路一一七巷三十二弄六號十樓",
    "台北市北投區天母西路一百一十七巷32弄6號十樓",
    "臺北市北投區 天母西路 117 巷 32 弄 6 號 10 樓",
    "臺北市北投區天母西路１１７巷３２弄６號１０樓",
    "臺北市北投區天母西路117巷32弄6號10F",
])
def test_any_way_of_writing_numbers(typed):
    a = A.parse(typed)
    assert a.unit_key == "天母西路|117|32|6|10|"


def test_sub_numbers_and_basements():
    assert A.parse("臺北市大安區和平東路3段255巷12-1號").number == "12之1"
    assert A.parse("臺北市大安區和平東路3段255巷12號之1").number == "12之1"
    assert A.parse("臺北市大安區和平東路三段二五五巷十二號五樓之三").unit_key == "和平東路3段|255||12|5|3"
    assert A.parse("臺北市大安區和平東路3段255巷12號B1").floor == -1
    assert A.parse("新竹縣竹北市光明六路10號").road == "光明六路"            # numerals in a road name stay


def test_city_guessed_from_district():
    assert A.guess_county("北投區") == "臺北市" and A.guess_county("板橋區") == "新北市"
    assert A.guess_county("竹北市") == ""
    a = A.parse("北投區天母西路117巷32弄6號10樓", county_hint="臺北市")
    assert a.county == "臺北市" and a.district == "北投區"


def test_records_without_county_use_hints():
    a = A.parse("和平東路三段２５５巷１２號三樓", "臺北市", "大安區")
    assert a.county == "臺北市" and a.district == "大安區" and a.building_key == "和平東路3段|255||12"


def test_numbers():
    assert A.cn_number("二十三") == 23 and A.cn_number("十二") == 12 and A.cn_number("一百二十") == 120
    assert A.floor_number("十二層") == 12 and A.floor_number("地下一層") == -1
    assert A.floor_number("7") == 7 and A.floor_number("全") is None and A.floor_number("一層，二層") is None


# ---------------------------------------------------------------- records
def test_roc_date_and_year():
    assert lvr.roc_date("1150315") == pd.Timestamp(2026, 3, 15)
    assert lvr.roc_date("９９０１０２") == pd.Timestamp(2010, 1, 2)
    assert lvr.roc_year("0980601") == 2009


def test_recent_seasons_newest_first():
    s = lvr.recent_seasons(4, date(2026, 12, 18))
    assert s[0] == "115S3" and s[1] == "115S2" and s[3] == "114S4"


def test_sales_cleaning_takes_out_parking():
    s = lvr.to_sales(lvr.read_csv(sample.sales_csv()), "臺北市")
    assert len(s) > 100
    with_park = s[s["parking"] & ~s["parking_unpriced"]].iloc[0]
    assert with_park["price_ex_park"] < with_park["price"]
    assert with_park["ntd_ping"] == pytest.approx(with_park["price_ex_park"] / with_park["ping"])
    assert s["special"].any()                       # related-party remark detected
    assert set(s["class"]) >= {"highrise", "midrise", "walkup", "shop", "office", "house"}


def test_english_header_row_dropped():
    raw = lvr.read_csv(sample.sales_csv())
    assert raw.iloc[0]["鄉鎮市區"] != "The villages and towns urban district"


def test_columns_found_by_name_even_if_reordered():
    raw = lvr.read_csv(sample.sales_csv())
    raw = raw[list(reversed(raw.columns))]
    s = lvr.to_sales(raw, "臺北市")
    assert s["ntd_ping"].median() > 100_000


def test_rent_cleaning_drops_room_sublets():
    raw = lvr.read_csv(sample.rents_csv())
    raw.loc[0, "出租型態"] = "分租雅房"
    r = lvr.to_rents(raw, "臺北市")
    assert "RRSAMPLE00001" not in set(r["id"])
    assert r["ntd_ping_month"].between(500, 6000).all()


def test_asset_class_from_use_and_floor():
    # Sales files only carry five building types; shops and offices come from use and floor.
    assert lvr.asset_class("住宅大樓(11層含以上有電梯)", "商業用", "一層，騎樓") == "shop"
    assert lvr.asset_class("住宅大樓(11層含以上有電梯)", "商業用", "五層") == "highrise"
    assert lvr.asset_class("華廈(10層含以下有電梯)", "辦公用", "三層") == "office"
    assert lvr.asset_class("店面(店鋪)", "", "") == "shop"
    assert lvr.asset_class("公寓(5樓含以下無電梯)", "住家用", "二層") == "walkup"


def test_special_remarks():
    assert lvr.SPECIAL.search("親友、員工、共有人或其他特殊關係間之交易；")
    assert lvr.SPECIAL.search("預售屋、或土地及建物分件登記案件；")
    assert not lvr.SPECIAL.search("陽臺外推；其他增建；")         # common, kept


def test_real_lease_format():
    raw = lvr.read_csv(sample.rents_csv())
    assert raw["交易標的"].iloc[0] == "租賃房屋"
    r = lvr.to_rents(raw, "臺北市")
    assert len(r) > 100 and r["floors_total"].notna().all()


# ---------------------------------------------------------------- comparables
@pytest.fixture(scope="module")
def data():
    s = lvr.to_sales(lvr.read_csv(sample.sales_csv()), "臺北市")
    r = lvr.to_rents(lvr.read_csv(sample.rents_csv()), "臺北市")
    return s, r


def test_same_building_first(data):
    s, _ = data
    c = C.select(s, A.parse(sample.SAMPLE_ADDRESS), "highrise", "ntd_ping", 30)
    assert c.level == "building" and c.n >= C.MIN_N
    assert not c.records["special"].any()
    assert 850_000 < c.median() < 1_050_000


def test_falls_back_to_district(data):
    s, _ = data
    c = C.select(s, A.parse("臺北市大安區新生南路三段1號"), "highrise", "ntd_ping", 30)
    assert c.level in ("district", "road") and c.n > 0


def test_same_lane_before_road(data):
    s, _ = data
    a = A.parse("臺北市大安區和平東路三段255巷99號")          # no record at no. 99, many in lane 255
    c = C.select(s, a, "highrise", "ntd_ping", 30)
    assert c.level == "lane" and c.counts["building"] == 0 and c.counts["lane"] >= C.MIN_N


def test_level_can_be_forced(data):
    s, _ = data
    c = C.select(s, A.parse(sample.SAMPLE_ADDRESS), "highrise", "ntd_ping", 30, level="district")
    assert c.level == "district" and c.n >= c.counts["building"]


def test_lease_renewals_deduplicated():
    raw = lvr.read_csv(sample.rents_csv())
    dup = pd.concat([raw, raw.iloc[[1]]], ignore_index=True)
    assert len(lvr.to_rents(dup, "臺北市")) == len(lvr.to_rents(raw, "臺北市"))


def test_building_facts(data):
    s, r = data
    a = A.parse(sample.SAMPLE_ADDRESS)
    f = C.building_facts(C.same_building(s, a), C.same_building(r, a))
    assert f["year_built"] == 2009 and f["floors"] == 12 and f["class"] == "highrise"


# ---------------------------------------------------------------- rules
def test_gains_tax_rates():
    assert rules.gains_tax_rate(1, "individual") == 0.45
    assert rules.gains_tax_rate(3, "individual") == 0.35
    assert rules.gains_tax_rate(7, "individual") == 0.20
    assert rules.gains_tax_rate(12, "individual") == 0.15
    assert rules.gains_tax_rate(12, "company") == 0.20
    assert rules.gains_tax(100, 120, 3, "individual") == 0        # no tax on a loss


def test_loan_caps():
    assert rules.ltv_cap("second", "臺北市", 30e6, True) == (0.70, "second_home")
    assert rules.ltv_cap("second", "臺北市", 75e6, True) == (0.30, "high_price")
    assert rules.ltv_cap("first", "臺中市", 45e6, True) == (0.30, "high_price")   # 40m elsewhere
    assert rules.ltv_cap("third", "高雄市", 10e6, True)[0] == 0.30
    assert rules.ltv_cap("company", "臺北市", 10e6, False)[0] is None              # commercial: bank practice


# ---------------------------------------------------------------- engine
def test_engine_one_year_no_loan_by_hand():
    p = engine.Property(ping=30, rent_month=50_000, holding_tax=20_000, insurance=3_000, market_value=25e6)
    s = engine.Scenario(price=25e6, acq_costs=0.02, hold=1, ltv=0, rent_growth=0, vacancy=0.05, maintenance=0.05,
                        price_growth=0.02, selling_costs=0.03, owner="individual")
    r = engine.run(p, s)
    egi = 600_000 * 0.95
    noi = egi - 23_000 - egi * 0.05
    sale = 25e6 * 1.02 * 0.97
    tax = max(0, sale - 25e6 * 1.02) * 0.45
    assert r.rows[0].noi == pytest.approx(noi)
    assert r.unlevered_irr == pytest.approx((noi + sale - tax) / (25e6 * 1.02) - 1, abs=1e-6)


def test_overpaying_lowers_return_with_growth_exit():
    p = engine.Property(ping=30, rent_month=50_000, holding_tax=20_000, insurance=3_000, market_value=25e6)
    s = engine.Scenario(price=25e6)
    a, b = engine.run(p, s), engine.run(p, replace(s, price=28e6))
    assert b.levered_irr < a.levered_irr


def test_max_price_hits_target_and_respects_high_price_cap():
    p = engine.Property(ping=60, rent_month=110_000, holding_tax=60_000, insurance=3_000, market_value=60e6)
    s = engine.Scenario(price=60e6, target_irr=0.035, ltv=0.70)
    cap = lambda pr: 0.30 if pr >= 70e6 else 0.70  # noqa: E731
    mp = engine.max_price_for_target(p, s, cap)
    assert mp is not None
    got = engine.run(p, replace(s, price=mp, ltv=cap(mp))).levered_irr
    assert got == pytest.approx(0.035, abs=1e-4)


def test_yield_exit_mode():
    p = engine.Property(ping=30, rent_month=50_000, holding_tax=0, insurance=0)
    s = engine.Scenario(price=25e6, exit_mode="yield", exit_yield=0.02, hold=5, ltv=0, maintenance=0, vacancy=0,
                        rent_growth=0, owner="none")
    r = engine.run(p, s)
    assert r.exit_value == pytest.approx(600_000 / 0.02)


def test_sensitivity_shape():
    p = engine.Property(ping=30, rent_month=50_000, holding_tax=20_000, insurance=3_000, market_value=25e6)
    g = engine.sensitivity(p, engine.Scenario(price=25e6), [24e6, 25e6, 26e6], [0.0, 0.01, 0.02])
    assert len(g) == 3 and len(g[0]) == 3 and g[0][2] > g[2][0]


# ---------------------------------------------------------------- Excel
def test_excel_report():
    cf = pd.DataFrame({"Year": [2027], "Rent": [600_000.0], "Vacancy": [0.05]})
    sens = pd.DataFrame([[0.04]], index=["NT$25m"], columns=["1.00%"])
    comps = pd.DataFrame({"NT$/ping": [900_000]})
    data = report.build("臺北市大安區", "Flat", "Individual", {"Price": (25e6, report.NTD)},
                        {"IRR": (0.04, report.PCT)}, cf, sens, comps, ["note"])
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["Summary", "Cash flow", "Sensitivity", "Comparable sales", "Sources & limits"]


def test_same_unit_history(data):
    s, _ = data
    a = A.parse(sample.SAMPLE_ADDRESS)
    unit = C.same_unit(s, a)
    assert a.unit_key == "和平東路3段|255||12|5|"
    assert len(unit) >= 1 and (unit["floor"] == 5).all()
    assert C.same_unit(s, A.parse("臺北市大安區和平東路三段255巷12號")).empty    # no floor given


# ---------------------------------------------------------------- 新青安 and owner-occupiers
def test_qingan_schedule_matches_published_example():
    # NT$10m, 40 years, 5 interest-only years: NT$14.8k a month at 1.775 %, ~NT$33.9k once repayments start.
    _, _, monthly = engine.schedule(10_000_000, rules.qingan_rate, 40, 5, 7)
    assert monthly[0] == pytest.approx(10_000_000 * 0.01775 / 12)
    assert monthly[3] == pytest.approx(10_000_000 * 0.019 / 12)
    assert 33_500 < monthly[5] < 34_300


def test_qingan_eligibility():
    assert rules.qingan_problems("臺北市", 30e6, 30, 1.5e6, False, 40) == []
    assert "qa_price" in rules.qingan_problems("臺中市", 25e6, 30, 1.5e6, False, 40)    # NT$20m cap
    assert "qa_owns" in rules.qingan_problems("臺北市", 30e6, 30, 1.5e6, True, 40)
    assert "qa_age" in rules.qingan_problems("臺北市", 30e6, 52, 1.5e6, False, 28)
    assert "qa_income" in rules.qingan_problems("臺北市", 30e6, 30, 2.5e6, False, 40)


def test_qingan_splits_the_loan_and_lowers_early_payments():
    p = engine.Property(ping=30, rent_month=50_000, holding_tax=15_000, insurance=3_000, market_value=25e6)
    base = engine.Scenario(price=25e6, ltv=0.8, rate=0.023, term=30, hold=10, owner="selfuse", vacancy=0)
    qa = replace(base, qingan_cap=10_000_000, qingan_grace=5, qingan_term=40)
    r0, r1 = engine.run(p, base), engine.run(p, qa)
    assert r1.loan_qingan == 10_000_000 and r1.loan == r0.loan
    assert r1.monthly_by_year[0] < r0.monthly_by_year[0]
    assert r1.monthly_by_year[5] > r1.monthly_by_year[4]          # repayments start in year 6


def test_selfuse_gains_tax():
    assert rules.gains_tax(30e6, 20e6, 7, "selfuse") == pytest.approx((10e6 - 4e6) * 0.10)
    assert rules.gains_tax(30e6, 20e6, 3, "selfuse") == pytest.approx(10e6 * 0.35)


def test_release_list_parsed(monkeypatch, tmp_path):
    page = tmp_path / "list.html"
    page.write_text("onclick=\"javaScript:downloadLast('20261011');\" … downloadLast('20261001');")
    monkeypatch.setattr(lvr, "get_file", lambda *a, **k: page)
    assert lvr.release_dates() == ["20261001", "20261011"]


def test_payback_and_breakeven():
    from twunderwriter.engine import Property, Scenario, breakeven_rent_month, payback_years, rent_for_target, run
    p = Property(ping=30, rent_month=40_000, holding_tax=20_000, insurance=0, market_value=20_000_000)
    s = Scenario(price=20_000_000, ltv=0.6, rate=0.025, hold=10, price_growth=0.03)
    with_sale, cash_only = payback_years(p, s)
    assert with_sale is not None and with_sale <= 10
    assert cash_only is None or cash_only > with_sale
    be = breakeven_rent_month(p, s)
    r = run(Property(30, be, 20_000, 0, market_value=20_000_000), s).rows[0]
    assert abs(r.noi - run(p, s).debt_service) < 1
    rt = rent_for_target(p, s)
    assert rt is None or abs((run(Property(30, rt, 20_000, 0, market_value=20_000_000), s).levered_irr or 0) - s.target_irr) < 1e-3


def test_redevelopment_by_hand():
    from twunderwriter import redevelop as R
    r = R.Redev(price=20_000_000, ltv=0.5, rate=0.025, wait=6, hold_cost=50_000, new_ping=28, new_ppp=1_100_000,
                parking=1, parking_price=2_500_000)
    x = R.run(r)
    assert x.new_value == 28 * 1_100_000 + 2_500_000
    sale_net = x.new_value * 0.97
    tax = (sale_net - 20_400_000) * 0.20                      # individual, held 6 years
    expected = sale_net - tax - 10_000_000 - 10_400_000 - 6 * (250_000 + 50_000)
    assert abs(x.profit - expected) < 1
    be = R.breakeven_ppp(r)
    assert abs(R.run(R.Redev(**{**r.__dict__, "new_ppp": be})).profit) < 10


def test_presales_and_land():
    from twunderwriter import sample
    b = lvr.to_presales(lvr.read_csv(sample.presales_csv()), "臺北市")
    assert set(b["project"]) == {"和平新苑", "復興之星", "興隆綠境"}
    assert b["ntd_ping"].between(500_000, 2_000_000).all()
    land = lvr.to_land(lvr.read_csv(sample.sales_csv()), "臺北市")
    assert set(land["zone_class"]) == {"住", "商"} and (land["land_ping"] >= 10).all()
    assert len(lvr.to_sales(lvr.read_csv(sample.sales_csv()), "臺北市").query("target == '土地'")) == 0


def test_cancelled_presale_dropped():
    from twunderwriter import sample
    raw = lvr.read_csv(sample.presales_csv())
    raw.loc[raw.index[0], "解約情形"] = "1150901全部解約"
    assert len(lvr.to_presales(raw, "臺北市")) == len(lvr.to_presales(lvr.read_csv(sample.presales_csv()), "臺北市")) - 1


def test_residual_land_value():
    from dataclasses import replace
    from twunderwriter import develop as D
    p = D.Project(site_ping=300, land_ppp=1_500_000, far=2.25, sale_ppp=1_100_000, parking=20, build_ppp=250_000)
    r = D.run(p)
    assert abs(r.floor_area - 675) < 1e-9 and abs(r.saleable - 675 * 1.65) < 1e-9
    assert abs(r.revenue - (675 * 1.65 * 1_100_000 + 20 * 2_000_000)) < 1
    # profit = sales − every cost (cash flows add up)
    costs = r.land + r.land_costs + r.construction + r.soft + r.selling + r.interest
    assert abs(r.profit - (r.revenue - costs)) < 1
    v = D.max_land_ppp(p)
    assert abs(D.run(replace(p, land_ppp=v)).margin - 0.15) < 1e-6
    be = D.breakeven_sale_ppp(p)
    assert abs(D.run(replace(p, sale_ppp=be)).profit) < 100


def test_unquoted_comma_in_late_field():
    from twunderwriter import sample
    text = sample.presales_csv().decode("utf-8-sig").splitlines()
    cells = text[3].split(",")
    cells[-2] = cells[-2] + ",2F號"                  # 棟及號 written as "A棟5F,2F號"
    text[3] = ",".join(cells)
    df = lvr.read_csv(("\n".join(text)).encode("utf-8"))
    assert len(df) == len(lvr.read_csv(sample.presales_csv()))
    assert df.iloc[1]["棟及號"].endswith(",2F號") and df.iloc[1]["解約情形"] == cells[-1]


def test_joint_development_matches_developer_sheet():
    """A worked joint-development case (55/45 split): areas, costs, profit, own cash, phases and owners' shares."""
    from twunderwriter import joint as J
    j = J.Joint(site_m2=1159, cars=46, house_ppp=120, car_price=300, old_ping=555.77115, households=16,
                new_units=46, working_capital=6890, dev_share=0.45)
    r = J.run(j)
    a = r.areas
    assert abs(a.built - 2512.47) < 0.01 and abs(a.saleable - 2201.58) < 0.01
    assert abs(a.common_ratio - 0.27765) < 1e-4 and abs(a.owner_per_land - 3.45373) < 1e-4
    assert abs(r.sales - 125785.45) < 0.1
    assert abs(r.total_cost - 101882.85) < 0.1
    assert abs(r.own_cash - 42230.99) < 0.1
    assert abs(r.profit - 23902.6) < 0.1
    assert abs(r.margin_on_sales - 0.19003) < 1e-4 and abs(r.margin_on_cost - 0.23461) < 1e-4
    assert abs(r.breakeven_sales_rate - 0.33574) < 1e-4
    ph = J.phases(j, r)
    totals = [sum(x["pay"] for x in ph if x["phase"] == p) for p in (1, 2, 3, 4)]
    assert [round(t, 1) for t in totals] == [900.0, 2111.4, 26056.1, 13206.9]
    owners = J.owner_allocation(j, r, [21.417, 85.0025])
    assert abs(owners[0]["total"] - 9297.73) < 0.1 and abs(owners[1]["total"] - 36902.02) < 0.1
    be = J.breakeven_ppp(j)
    assert abs(J.run(J.Joint(**{**j.__dict__, "house_ppp": be})).profit) < 1
