"""Taiwan property underwriter — Streamlit app (中文 / English).

    streamlit run app.py

Pick what you want to do (buy to let, buy to live in, a shop or office, or a redevelopment),
type an address, and the app answers the few questions an investor asks first — cash needed,
monthly cash flow, years to get the money back, profit at sale, the price that still works —
using sale prices and rents recorded nearby in the government's open data (實價登錄).
"""
from __future__ import annotations

from dataclasses import replace

import pandas as pd
import streamlit as st

from twunderwriter import address as A
from twunderwriter import comps as C
from twunderwriter import develop, engine, joint, lvr, redevelop, report, rules, sample
from twunderwriter.engine import Property, Scenario
from twunderwriter.http import SourceError
from twunderwriter.i18n import LIMITS, t
from twunderwriter.profiles import DEFAULT_FOR_ASSET, HOME, PROFILES

st.set_page_config(page_title="Taiwan property underwriter · 台灣不動產投資試算", page_icon="🏙️", layout="wide")

lang = "zh" if st.sidebar.radio(t("lang", "zh"), ["中文", "English"], horizontal=True) == "中文" else "en"
T = lambda key, **kw: t(key, lang, **kw)  # noqa: E731


# ---------------------------------------------------------------- formatting
def money(v, full: bool = False) -> str:
    """zh: 2,780萬 / 3.2億; en: NT$27.8m. full=True → NT$12,345 (small monthly amounts)."""
    if v is None or pd.isna(v):
        return "–"
    if abs(v) < 0.5:
        v = 0.0
    sign = "−" if v < 0 else ""
    a = abs(v)
    if full or a < 100_000:
        return f"{sign}NT${a:,.0f}"
    if lang == "zh":
        return f"{sign}{a / 1e8:,.2f}億" if a >= 1e8 else f"{sign}{a / 1e4:,.0f}萬"
    return f"{sign}NT${a / 1e6:,.2f}m" if a >= 1e6 else f"{sign}NT${a / 1e3:,.0f}k"


wan_fmt = "%d 萬" if lang == "zh" else "NT$%d0k"
yr_fmt = "%d 年" if lang == "zh" else "%d years"


def signed(v, full: bool = False) -> str:
    return ("+" if v >= 0 else "") + money(v, full)


def per_ping(v) -> str:
    if v is None or pd.isna(v):
        return "–"
    return f"{v / 1e4:,.1f} 萬/坪" if lang == "zh" else f"NT${v:,.0f}/ping"


def rent_pp(v) -> str:
    if v is None or pd.isna(v):
        return "–"
    return f"{v:,.0f} 元/坪/月" if lang == "zh" else f"NT${v:,.0f}/ping/mo"


def pct(v, dec=1):
    return "n/a" if v is None or pd.isna(v) else f"{v * 100:.{dec}f}%"


def years_txt(n) -> str:
    if n is None:
        return T("never")
    return f"{n} 年" if lang == "zh" else f"{n} year{'s' if n != 1 else ''}"


def card(col, title: str, value: str, sub: str = "", color: str | None = None) -> None:
    with col.container(border=True):
        st.caption(title)
        st.markdown(f"### :{color}[{value}]" if color else f"### {value}")
        if sub:
            st.markdown(sub)


# ---------------------------------------------------------------- data
DATA_VERSION = 3          # raise when the cleaning in lvr.py changes, so cached tables are rebuilt


@st.cache_data(show_spinner=False, ttl=7 * 86400)
def load_county(county: str, kind: str, n: int, use_sample: bool, version: int = DATA_VERSION):
    if use_sample:
        data = {"a": sample.sales_csv, "land": sample.sales_csv, "b": sample.presales_csv, "c": sample.rents_csv}[kind]()
        return lvr.CLEANERS[kind](lvr.read_csv(data), county), ["sample"]
    return lvr.load(county, kind, n)


# ---------------------------------------------------------------- sidebar
MODES = ["rent", "home", "commercial", "redev", "develop", "joint"]
ASSETS = {"flat": "asset_flat", "house": "asset_house", "shop": "asset_shop", "office": "asset_office"}
with st.sidebar:
    mode = st.radio(T("mode"), MODES, format_func=lambda k: T(f"mode_{k}"))
    st.caption(T(f"mode_{mode}_note"))
    if mode in ("redev", "develop", "joint"):
        asset = "flat"
    else:
        assets = ["shop", "office"] if mode == "commercial" else ["flat", "house"]
        asset = st.radio(T("asset"), assets, format_func=lambda k: T(ASSETS[k]), horizontal=True)
    if mode in ("home", "redev", "develop", "joint"):
        pkey, prof = ("home", HOME) if mode == "home" else ("second", PROFILES["second"])
    else:
        pkeys = list(PROFILES)
        pkey = st.selectbox(T("profile"), pkeys, index=pkeys.index(DEFAULT_FOR_ASSET[asset]),
                            format_func=lambda k: T(f"p_{k}"), help=T("profile_help"))
        prof = PROFILES[pkey]
    use_sample = st.toggle(T("sample"), value=False, help=T("sample_help"))
    q = st.text_input(T("address"), value=sample.SAMPLE_ADDRESS if use_sample else "", placeholder=T("address_ph"))
    n_seasons = st.slider(T("seasons"), 2, 20, 8, help=T("seasons_help"))
    st.caption(T("sources"))
    st.divider()
    st.markdown(f"{T('built_by')}  \n{T('built_by2')}  \n"
                "[LinkedIn](https://www.linkedin.com/in/kaitingfu) · "
                "[GitHub](https://github.com/EmmaFu426/taiwan-property-underwriter)")

st.title(T("app_title"))
st.write(T(f"intro_{mode}"))
if use_sample:
    st.info(T("sample_mode"))
if not q:
    st.stop()

addr = A.parse(q)
if addr.county not in A.COUNTY_CODES and addr.district:
    counties = list(A.COUNTY_CODES)
    guess = A.guess_county(addr.district)
    county = st.selectbox(T("which_county", d=addr.district), counties,
                          index=counties.index(guess) if guess else 0,
                          format_func=lambda c: c if lang == "zh" else f"{c} ({A.COUNTY_EN[c]})")
    addr = A.parse(q, county_hint=county)
if addr.county not in A.COUNTY_CODES or not addr.district:
    st.error(T("need_county"))
    st.stop()

errors, seasons = {}, []
sales = rents = None
with st.spinner(T("loading")):
    try:
        sales, seasons = load_county(addr.county, "a", n_seasons, use_sample, DATA_VERSION)
    except (SourceError, OSError, ValueError, KeyError) as e:
        errors[T("sales_src")] = str(e)
    try:
        rents, _ = load_county(addr.county, "c", n_seasons, use_sample, DATA_VERSION)
    except (SourceError, OSError, ValueError, KeyError) as e:
        errors[T("rent_src")] = str(e)
for src, msg in errors.items():
    st.warning(T("src_fail", src=src, msg=msg))

county_label = addr.county if lang == "zh" else f"{addr.county} ({A.COUNTY_EN.get(addr.county, '')})"
quarters = [x for x in seasons if x not in ("latest", "sample") and not x.isdigit()]
releases = sorted(x for x in seasons if x.isdigit())
cov = []
if quarters:
    cov.append(T("cov_quarters", a=quarters[-1], b=quarters[0], n=len(quarters)))
if releases:
    cov.append(T("cov_releases", a=f"{releases[0][:4]}-{releases[0][4:6]}-{releases[0][6:]}",
                 b=f"{releases[-1][:4]}-{releases[-1][4:6]}-{releases[-1][6:]}", n=len(releases)))
if "latest" in seasons:
    cov.append(T("latest"))
if "sample" in seasons:
    cov.append("sample")
st.subheader(addr.label or q)


# ================================================================ land development (developer)
def wan(v) -> str:
    return "–" if v is None or pd.isna(v) else (f"{v / 1e4:,.1f} 萬" if lang == "zh" else f"NT${v:,.0f}")


# ================================================================ urban renewal, joint development (developer)
if mode == "joint":
    presales = None
    with st.spinner(T("loading")):
        try:
            presales, _ = load_county(addr.county, "b", n_seasons, use_sample, DATA_VERSION)
        except (SourceError, OSError, ValueError, KeyError) as e:
            st.warning(T("src_fail", src=T("presale_src"), msg=str(e)))
    # What new flats and parking sell for nearby: pre-sales, same road if there are enough, else the
    # district, last two years.
    pre = presales if presales is not None else pd.DataFrame()
    if not pre.empty:
        pre = pre[~pre["special"] & (pre["district"] == addr.district) & pre["class"].isin(lvr.RESIDENTIAL)]
        pre = pre[pre["date"] >= pre["date"].max() - pd.DateOffset(years=2)] if len(pre) else pre
    road_pre = pre[pre["road"].map(A.road_key) == A.road_key(addr.road)] if len(pre) and addr.road else pre.iloc[0:0]
    pre_used, pre_lvl = (road_pre, "road") if len(road_pre) >= 8 else (pre, "district")
    pre_ok = pre_used[~pre_used["parking_unpriced"]] if len(pre_used) else pre_used
    pre_ppp = float(pre_ok["ntd_ping"].median()) if len(pre_ok) else None
    parks = pre["park_price_each"].dropna() if len(pre) else pd.Series(dtype=float)
    parks = parks[parks > 0]
    park_med = float(parks.median()) if len(parks) else None

    st.markdown("📍 " + " · ".join([
        T("dev_sum_pre", p=T("prod_res"), v=per_ping(pre_ppp), lvl=T(f"lvl_{pre_lvl}"), n=len(pre_ok)),
        T("j_sum_park", v=money(park_med), n=len(parks)),
    ]))
    with st.expander(T("dev_details")):
        st.caption(f"{county_label} · " + T("seasons_used", s=" ＋ ".join(cov) or "–"))
        if len(pre):
            g = pre.groupby("project").agg(n=("ntd_ping", "size"), ppp=("ntd_ping", "median"),
                                           park=("park_price_each", "median"),
                                           road=("road", "first"), last=("date", "max")).reset_index()
            g["same"] = g["road"].map(A.road_key) == A.road_key(addr.road)
            g = g.sort_values(["same", "last"], ascending=[False, False]).head(20)
            st.markdown(f"**{T('dev_projects')}**")
            st.dataframe(pd.DataFrame({T("dev_p_name"): g["project"].replace("", "–"), T("dev_p_road"): g["road"],
                                       T("dev_p_n"): g["n"], T("h_ppp"): (g["ppp"] / 1e4).round(1),
                                       T("j_p_park"): (g["park"] / 1e4).round(0),
                                       T("dev_p_last"): g["last"].dt.date}), hide_index=True, width="stretch")
        else:
            st.caption(T("dev_no_pre"))

    # Bonus floor area: the items the project expects, added up and capped.
    with st.expander(T("j_bonus_items")):
        st.caption(T("j_bonus_note"))
        btab = pd.DataFrame([{T("j_b_use"): True, T("j_b_level"): lv, T("j_b_item"): it, T("j_b_pct"): p * 100}
                             for lv, it, p in joint.BONUS_ITEMS])
        bed = st.data_editor(btab, hide_index=True, width="stretch", num_rows="dynamic",
                             column_config={T("j_b_pct"): st.column_config.NumberColumn(format="%.1f%%")})
        bonus_cap = st.number_input(T("j_bonus_cap"), 0, 200, 50, 5)
        picked = float(bed.loc[bed[T("j_b_use")].fillna(False).astype(bool), T("j_b_pct")].fillna(0).sum())
        st.caption(T("j_bonus_sum", s=f"{picked:.1f}", c=bonus_cap, u=f"{min(picked, bonus_cap):.1f}"))
    bonus_default = int(round(min(picked, bonus_cap)))

    st.markdown(f"#### {T('your_terms')}")
    with st.container(border=True):
        r1 = st.columns(4)
        site_m2 = r1[0].number_input(T("j_site"), 10.0, 1_000_000.0, 1000.0, 10.0, help=T("j_site_help"))
        zone = r1[1].radio(T("dev_zone"), ["住", "商"], horizontal=True, format_func=lambda z: T(f"zone_{z}"))
        coverage = r1[2].number_input(T("dev_coverage"), 10, 100, 45 if zone == "住" else 70, 5, help=T("dev_coverage_help"))
        far = r1[3].number_input(T("dev_far"), 20, 2000, 225 if zone == "住" else 560, 5, help=T("dev_far_help"))
        r2 = st.columns(4)
        b_ren = r2[0].number_input(T("j_bonus_ren"), 0, 200, bonus_default, 1, help=T("j_bonus_ren_help"),
                                   key=f"bren_{bonus_default}")
        b_dis = r2[1].number_input(T("j_bonus_dis"), 0, 100, 30, 1, help=T("j_bonus_dis_help"))
        owner_pct = r2[2].slider(T("j_owner_share"), 30, 80, 55, 1, format="%d%%", help=T("j_owner_share_help"))
        cars = r2[3].number_input(T("j_cars"), 0, 5000, int(round(site_m2 * 0.3025 * far / 100 / 18)), 1,
                                  help=T("j_cars_help"))
        r3 = st.columns(4)
        house_wan = r3[0].number_input(T("j_house_ppp"), 1.0, 1000.0, float(round((pre_ppp or 800_000) / 1e4, 1)), 1.0,
                                       help=T("j_house_ppp_help"))
        car_wan = r3[1].number_input(T("j_car_price"), 0.0, 2000.0, float(round((park_med or 2_500_000) / 1e4, -1)), 10.0,
                                     help=T("j_car_price_help"))
        build_wan = r3[2].number_input(T("dev_build"), 5.0, 100.0, 30.0, 0.5, help=T("dev_build_help"))
        months = r3[3].number_input(T("j_months"), 6, 120, 48, 6, help=T("j_months_help"))
        r4 = st.columns(4)
        old_ping = r4[0].number_input(T("j_old_ping"), 0.0, 100_000.0, round(site_m2 * 0.3025 * 1.6, 1), 1.0,
                                      help=T("j_old_ping_help"))
        households = r4[1].number_input(T("j_households"), 0, 10_000, max(1, int(round(old_ping / 30))), 1)
        build_loan = r4[2].slider(T("j_build_loan"), 0, 90, 70, 5, format="%d%%") / 100
        rate = r4[3].number_input(T("rate"), 0.0, 15.0, 3.5, 0.05, format="%.2f") / 100
    with st.expander(T("more")):
        st.caption(T("more_note"))
        e = st.columns(4)
        floors_below = e[0].number_input(T("j_floors_below"), 0, 10, 3, 1)
        excavation = e[1].number_input(T("j_excavation"), 0.0, 100.0, 72.5, 0.5) / 100
        new_units = e[2].number_input(T("j_new_units"), 0, 10_000, max(1, int(cars)), 1, help=T("j_new_units_help"))
        car_split = e[3].slider(T("j_car_split"), 0, 100, 50, 5, format="%d%%") / 100
        f = st.columns(4)
        sales_fee = f[0].number_input(T("j_sales_fee"), 0.0, 20.0, 6.0, 0.5) / 100
        mgmt_fee = f[1].number_input(T("j_mgmt_fee"), 0.0, 20.0, 4.0, 0.5) / 100
        tax_rate = f[2].number_input(T("j_tax_rate"), 0.0, 10.0, 1.0, 0.1) / 100
        land_cost = f[3].number_input(T("j_land_cost"), 0.0, 10_000_000.0, 0.0, 100.0, help=T("j_land_cost_help"))
        g_ = st.columns(4)
        design_fee = g_[0].number_input(T("j_design"), 0.0, 100_000.0, 2000.0, 100.0)
        planning_fee = g_[1].number_input(T("j_planning"), 0.0, 100_000.0, 1000.0, 100.0)
        rent_ppm = g_[2].number_input(T("j_rent_sub"), 0, 10_000, 1000, 100, help=T("j_rent_sub_help")) / 1e4
        rent_months = g_[3].number_input(T("j_rent_months"), 0, 120, int(months), 6)
        h_ = st.columns(4)
        moving = h_[0].number_input(T("j_moving"), 0.0, 1000.0, 5.0, 0.5)
        wc = h_[1].number_input(T("j_wc"), 0.0, 10_000_000.0, 0.0, 100.0, help=T("j_wc_help"))
        deposit = h_[2].number_input(T("j_deposit"), 0.0, 100.0, 30.0, 5.0, help=T("j_deposit_help")) / 100
        years_j = h_[3].number_input(T("j_years"), 0.5, 20.0, 3.5, 0.5)

    jj = joint.Joint(site_m2=site_m2, coverage=coverage / 100, far=far / 100, floors_below=int(floors_below),
                     excavation=excavation, bonus_renewal=b_ren / 100, bonus_disaster=b_dis / 100, cars=int(cars),
                     dev_share=1 - owner_pct / 100, dev_car_share=1 - car_split, house_ppp=house_wan, car_price=car_wan,
                     land_cost=land_cost, build_ppp=build_wan, new_units=int(new_units), sales_fee=sales_fee,
                     mgmt_fee=mgmt_fee, tax_rate=tax_rate, design_fee=design_fee, planning_fee=planning_fee,
                     old_ping=old_ping, households=int(households), rent_per_ping_month=rent_ppm,
                     rent_months=int(rent_months), moving_per_household=moving, build_loan=build_loan, rate=rate,
                     build_months=int(months), working_capital=wc, buyer_deposit=deposit, years=years_j)
    jr = joint.run(jj)
    ja = jr.areas
    be0 = joint.breakeven_ppp(jj, 0.0)
    be15 = joint.breakeven_ppp(jj, 0.15)
    floors_up = (ja.base + ja.renewal + ja.disaster + ja.seasand) / (ja.site_ping * jj.coverage) if jj.coverage else 0
    wan = lambda v: f"{v:,.0f} 萬" if lang == "zh" else f"NT${v / 100:,.1f}m"  # noqa: E731
    ping_t = lambda v: f"{v:,.1f} 坪" if lang == "zh" else f"{v:,.1f} ping"  # noqa: E731

    st.markdown(f"#### {T('answers')}")
    st.info(T("j_summary", b=ping_t(ja.built), s=ping_t(ja.saleable), c=pct(ja.common_ratio), o=f"{ja.owner_per_land:.2f}",
              sales=wan(jr.sales), cost=wan(jr.total_cost), p=wan(jr.profit), m=pct(jr.margin_on_sales),
              own=wan(jr.own_cash), be=pct(jr.breakeven_sales_rate)))
    good = 0.12 <= jr.margin_on_sales
    k = st.columns(3)
    card(k[0], T("j_q_size"), ping_t(ja.saleable),
         T("j_q_size_sub", b=ping_t(ja.built), c=pct(ja.common_ratio), f=f"{floors_up:.0f}"))
    card(k[1], T("j_q_owner"), ping_t(ja.owner_per_land),
         T("j_q_owner_sub", r=f"{ja.house_per_land:.2f}", o=owner_pct, c=pct(1 - jj.dev_car_share, 0)))
    card(k[2], T("j_q_sales"), wan(jr.sales),
         T("j_q_sales_sub", h=ping_t(jr.dev_houses), p=house_wan, n=f"{jr.dev_cars:.0f}", cp=car_wan))
    k = st.columns(3)
    card(k[0], T("j_q_cost"), wan(jr.total_cost),
         T("j_q_cost_sub", c=wan(jr.costs["construction"]), o=wan(jr.total_cost - jr.costs["construction"])))
    card(k[1], T("j_q_profit"), wan(jr.profit),
         T("j_q_profit_sub", m=pct(jr.margin_on_sales), c=pct(jr.margin_on_cost)),
         "green" if good else "orange" if jr.profit > 0 else "red")
    card(k[2], T("j_q_cash"), wan(jr.own_cash),
         T("j_q_cash_sub", l=wan(jr.loans), r=pct(jr.return_on_cash), be=pct(jr.breakeven_sales_rate)))
    k = st.columns(3)
    card(k[0], T("j_q_be"), f"{be0:,.1f} 萬/坪" if be0 and lang == "zh" else (f"NT${be0 * 1e4:,.0f}/ping" if be0 else "–"),
         T("j_q_be_sub", v=f"{be15:,.1f}" if be15 else "–", now=house_wan, pre=per_ping(pre_ppp)))

    with st.expander(T("j_x_areas")):
        rows_a = [("j_a_site", ja.site_ping), ("j_a_base", ja.base), ("j_a_ren", ja.renewal), ("j_a_dis", ja.disaster),
                  ("j_a_lobby", ja.lobby), ("j_a_plant", ja.plant), ("j_a_roof", ja.roof), ("j_a_exc", ja.excavation),
                  ("j_a_park", ja.parking), ("j_a_bcommon", ja.basement_common), ("j_a_gcommon", ja.ground_common),
                  ("j_a_built", ja.built), ("j_a_balcony", ja.balcony), ("j_a_saleable", ja.saleable)]
        st.dataframe(pd.DataFrame({T("dev_b_item"): [T(kk) for kk, _ in rows_a],
                                   T("j_ping"): [round(v, 2) for _, v in rows_a]}), hide_index=True, width="stretch")
        st.caption(T("j_a_note", c=pct(ja.common_ratio), r=f"{ja.house_per_land:.2f}", o=f"{ja.owner_per_land:.2f}"))
    with st.expander(T("j_x_costs")):
        names_c = ["land", "construction", "gas", "sales_fee", "management", "taxes", "design", "planning",
                   "pre_construction", "warranty", "interest", "rent_moving"]
        tbl_c = pd.DataFrame({T("dev_b_item"): [T(f"j_c_{n}") for n in names_c] + [T("j_c_total"), T("dev_b_profit")],
                              T("j_wan"): [jr.costs[n] for n in names_c] + [jr.total_cost, jr.profit],
                              T("dev_b_share"): [jr.costs[n] / jr.sales for n in names_c] + [jr.total_cost / jr.sales,
                                                                                           jr.margin_on_sales]})
        st.dataframe(tbl_c.style.format({T("j_wan"): "{:,.0f}", T("dev_b_share"): "{:.1%}"}), hide_index=True,
                     width="stretch")
        st.caption(T("j_c_note"))
    with st.expander(T("j_x_presale")):
        pt = joint.presale_table(jj, jr)
        st.dataframe(pd.DataFrame({T("j_p_rate"): [f"{x['rate']:.0%}" for x in pt],
                                   T("j_p_dep"): [round(x["deposits"]) for x in pt],
                                   T("j_p_own"): [round(x["own"]) for x in pt],
                                   T("j_p_ret"): [pct(x["return"]) for x in pt],
                                   T("j_p_year"): [pct(x["yearly"]) for x in pt]}), hide_index=True, width="stretch")
        st.caption(T("j_p_note", d=pct(deposit, 0), y=years_j))
    with st.expander(T("j_x_phases")):
        ph = joint.phases(jj, jr)
        tot = {p: sum(x["pay"] for x in ph if x["phase"] == p) for p in (1, 2, 3, 4)}
        st.dataframe(pd.DataFrame({T("j_ph"): [T(f"j_ph{p}") for p in tot], T("j_ph_own"): [round(v) for v in tot.values()]}),
                     hide_index=True, width="stretch")
        st.caption(T("j_ph_note", t=f"{sum(tot.values()):,.0f}", o=pct(1 - build_loan, 0)))
        st.dataframe(pd.DataFrame({T("j_ph"): [T(f"j_ph{x['phase']}") for x in ph],
                                   T("dev_b_item"): [T(f"j_i_{x['item']}") for x in ph],
                                   T("j_wan"): [round(x["amount"], 1) for x in ph],
                                   T("j_ph_billed"): [f"{x['billed']:.0%}" for x in ph],
                                   T("j_ph_ownr"): [f"{x['own']:.0%}" for x in ph],
                                   T("j_ph_own"): [round(x["pay"], 1) for x in ph]}), hide_index=True, width="stretch")
    with st.expander(T("j_x_owners")):
        st.caption(T("j_o_note", o=f"{ja.owner_per_land:.4f}"))
        otab = pd.DataFrame({T("j_o_unit"): ["A", "B", "C"], T("j_o_land"): [20.0, 15.0, 30.0]})
        oed = st.data_editor(otab, hide_index=True, width="stretch", num_rows="dynamic")
        lands_in = [float(v) for v in oed[T("j_o_land")].fillna(0)]
        alloc = joint.owner_allocation(jj, jr, lands_in)
        st.dataframe(pd.DataFrame({T("j_o_unit"): list(oed[T("j_o_unit")].fillna("")),
                                   T("j_o_land"): lands_in,
                                   T("j_o_house"): [round(x["house"], 2) for x in alloc],
                                   T("j_o_cars"): [round(x["cars"], 2) for x in alloc],
                                   T("j_o_value"): [round(x["total"]) for x in alloc]}), hide_index=True, width="stretch")
    with st.expander(T("j_x_sens")):
        ps, bs = [-0.1, -0.05, 0, 0.05, 0.1], [-0.1, 0, 0.1]
        grid = pd.DataFrame([[joint.run(replace(jj, house_ppp=jj.house_ppp * (1 + a_), build_ppp=jj.build_ppp * (1 + b_)))
                              .margin_on_sales for b_ in bs] for a_ in ps],
                            index=[f"{jj.house_ppp * (1 + a_):,.1f}" for a_ in ps],
                            columns=[T("dev_cost_col", v=f"{jj.build_ppp * (1 + b_):,.1f} 萬") for b_ in bs])
        st.caption(T("j_sens_note"))
        st.dataframe(grid.map(lambda v: pct(v)), width="stretch")
    with st.expander(T("j_x_terms")):
        for line_ in T("j_terms").split("\n"):
            st.markdown(f"- {line_}")
    with st.expander(T("limits")):
        for line_ in LIMITS[lang] + [T("j_limit")]:
            st.markdown(f"- {line_}")
    st.stop()


if mode == "develop":
    presales = lands = None
    with st.spinner(T("loading")):
        try:
            presales, _ = load_county(addr.county, "b", n_seasons, use_sample, DATA_VERSION)
        except (SourceError, OSError, ValueError, KeyError) as e:
            st.warning(T("src_fail", src=T("presale_src"), msg=str(e)))
        try:
            lands, _ = load_county(addr.county, "land", n_seasons, use_sample, DATA_VERSION)
        except (SourceError, OSError, ValueError, KeyError) as e:
            st.warning(T("src_fail", src=T("land_src"), msg=str(e)))

    PRODUCTS = ["res", "shop", "office", "factory"]
    top = st.columns([1, 2])
    zone = top[0].radio(T("dev_zone"), ["住", "商"], horizontal=True, format_func=lambda z: T(f"zone_{z}"))
    product = top[1].radio(T("dev_product"), PRODUCTS, horizontal=True, format_func=lambda k: T(f"prod_{k}"),
                           help=T("dev_product_help"))
    # What the finished product sells for nearby: pre-sales of that kind, same road if there are enough,
    # else the district (last two years); for shops, offices and factories with few pre-sales, existing sales.
    pre = presales if presales is not None else pd.DataFrame()
    if not pre.empty:
        pre = pre[~pre["special"] & ~pre["parking_unpriced"] & (pre["district"] == addr.district)]
        pre = pre[pre["date"] >= pre["date"].max() - pd.DateOffset(years=2)] if len(pre) else pre
    kinds = lvr.RESIDENTIAL if product == "res" else {product}
    pre_k = pre[pre["class"].isin(kinds)] if len(pre) else pre
    same_road = pre_k[pre_k["road"].map(A.road_key) == A.road_key(addr.road)] if len(pre_k) and addr.road else pre_k.iloc[0:0]
    pre_used, pre_lvl = (same_road, "road") if len(same_road) >= 8 else (pre_k, "district")
    pre_ppp = float(pre_used["ntd_ping"].median()) if len(pre_used) else None
    price_src = "presale"
    if product != "res" and len(pre_used) < 8:
        alt = C.select(sales, addr, product, "ntd_ping", None)
        if alt.n:
            pre_ppp, pre_lvl, price_src, n_used = alt.median(), alt.level, "sales", alt.n
    n_used = len(pre_used) if price_src == "presale" else n_used
    ld = lands if lands is not None else pd.DataFrame()
    if not ld.empty:
        ld = ld[(ld["district"] == addr.district) & (ld["zone_class"] == zone)]
        ld = ld[ld["date"] >= ld["date"].max() - pd.DateOffset(years=3)] if len(ld) else ld
    land_med = float(ld["ntd_ping_land"].median()) if len(ld) else None

    st.markdown("📍 " + " · ".join([
        T("dev_sum_pre" if price_src == "presale" else "dev_sum_sales", p=T(f"prod_{product}"), v=per_ping(pre_ppp),
          lvl=T(f"lvl_{pre_lvl}"), n=n_used),
        T("dev_sum_land", z=T(f"zone_{zone}"), v=per_ping(land_med), n=len(ld)),
    ]))
    with st.expander(T("dev_details")):
        st.caption(f"{county_label} · " + T("seasons_used", s=" ＋ ".join(cov) or "–"))
        if len(pre):
            g = pre.groupby("project").agg(n=("ntd_ping", "size"), ppp=("ntd_ping", "median"),
                                           road=("road", "first"), last=("date", "max")).reset_index()
            g["same"] = g["road"].map(A.road_key) == A.road_key(addr.road)
            g = g.sort_values(["same", "last"], ascending=[False, False]).head(20)
            st.markdown(f"**{T('dev_projects')}**")
            st.dataframe(pd.DataFrame({T("dev_p_name"): g["project"].replace("", "–"), T("dev_p_road"): g["road"],
                                       T("dev_p_n"): g["n"], T("h_ppp"): (g["ppp"] / 1e4).round(1),
                                       T("dev_p_last"): g["last"].dt.date}), hide_index=True, width="stretch")
        else:
            st.caption(T("dev_no_pre"))
        if len(ld):
            st.markdown(f"**{T('dev_lands')}**")
            st.dataframe(pd.DataFrame({T("h_date"): ld["date"].dt.date, T("dev_l_parcel"): ld["address"],
                                       T("dev_l_zone"): ld["zone"], T("dev_l_ping"): ld["land_ping"].round(1),
                                       T("h_total"): ld["price"].map(lambda v: f"{v:,.0f}"),
                                       T("dev_l_ppp"): (ld["ntd_ping_land"] / 1e4).round(1)})
                         .sort_values(T("h_date"), ascending=False), hide_index=True, width="stretch")
            st.caption(T("dev_land_note"))
        else:
            st.caption(T("dev_no_land"))

    P_RATIO = {"res": 1.65, "shop": 1.6, "office": 1.55, "factory": 1.3}
    P_BUILD = {"res": 25.0, "shop": 25.0, "office": 27.0, "factory": 15.0}
    P_PARK = {"res": 40, "shop": 60, "office": 50, "factory": 100}
    st.markdown(f"#### {T('your_terms')}")
    with st.container(border=True):
        r1 = st.columns(3)
        site = r1[0].number_input(T("dev_site"), 10.0, 100_000.0, 300.0, 10.0)
        land_wan = r1[1].number_input(T("dev_land_ask"), 1.0, 5_000.0,
                                      float(round((land_med or 2_000_000) / 1e4, -1)), 10.0, help=T("dev_land_ask_help"))
        sale_wan = r1[2].number_input(T("dev_sale_ppp"), 1.0, 1_000.0, float(round((pre_ppp or 800_000) / 1e4, 1)), 1.0,
                                      help=T("dev_sale_ppp_help"), key=f"sale_{product}")
        r2 = st.columns(3)
        far = r2[0].number_input(T("dev_far"), 20, 2000, 225 if zone == "住" else 560, 5, help=T("dev_far_help"))
        coverage = r2[1].number_input(T("dev_coverage"), 10, 100, 45 if zone == "住" else 70, 5, help=T("dev_coverage_help"))
        bonus = r2[2].slider(T("dev_bonus"), 0, 100, 0, 5, format="%d%%", help=T("dev_bonus_help"))
        r3 = st.columns(4)
        build_wan = r3[0].number_input(T("dev_build"), 5.0, 100.0, P_BUILD[product], 0.5, help=T("dev_build_help"),
                                       key=f"build_{product}")
        land_ltv = r3[1].slider(T("dev_land_ltv"), 0, 80, 60, 5, format="%d%%") / 100
        build_ltv = r3[2].slider(T("dev_build_ltv"), 0, 90, 60, 5, format="%d%%") / 100
        rate = r3[3].number_input(T("rate"), 0.0, 15.0, 3.0, 0.05, format="%.2f") / 100
        loan_box = st.empty()
    with st.expander(T("more")):
        st.caption(T("more_note"))
        e = st.columns(4)
        sale_ratio = e[0].number_input(T("dev_sale_ratio"), 1.0, 3.0, P_RATIO[product], 0.05, help=T("dev_sale_ratio_help"),
                                       key=f"ratio_{product}")
        gfa_ratio = e[1].number_input(T("dev_gfa_ratio"), 1.0, 4.0, 1.9, 0.05, help=T("dev_gfa_ratio_help"))
        default_park = int(round(site * far / 100 * (1 + bonus / 100) * sale_ratio / P_PARK[product]))
        parking = e[2].number_input(T("dev_parking"), 0, 10_000, default_park, 1)
        park_wan = e[3].number_input(T("dev_park_price"), 0.0, 2_000.0, 250.0, 10.0)
        f = st.columns(4)
        permit = f[0].slider(T("dev_permit"), 0, 5, 1, 1, format=yr_fmt, help=T("dev_permit_help"))
        build_y = f[1].slider(T("dev_build_years"), 1, 8, 3, 1, format=yr_fmt)
        margin_t = f[2].slider(T("dev_margin"), 0, 40, 15, 1, format="%d%%", help=T("dev_margin_help")) / 100
        presale = f[3].number_input(T("dev_presale"), 0.0, 50.0, 10.0, 1.0, help=T("dev_presale_help")) / 100
        g_ = st.columns(4)
        soft = g_[0].number_input(T("dev_soft"), 0.0, 50.0, 10.0, 1.0, help=T("dev_soft_help")) / 100
        selling = g_[1].number_input(T("dev_selling"), 0.0, 30.0, 8.0, 0.5, help=T("dev_selling_help")) / 100
        land_costs = g_[2].number_input(T("dev_land_costs"), 0.0, 20.0, 3.0, 0.5) / 100

    pj = develop.Project(site_ping=site, land_ppp=land_wan * 1e4, far=far / 100, bonus=bonus / 100,
                         sale_ratio=sale_ratio, gfa_ratio=gfa_ratio, sale_ppp=sale_wan * 1e4, parking=int(parking),
                         parking_price=park_wan * 1e4, build_ppp=build_wan * 1e4, soft=soft, selling=selling,
                         land_costs=land_costs, permit_years=int(permit), build_years=int(build_y),
                         presale_cash=presale, land_ltv=land_ltv, build_ltv=build_ltv, rate=rate, margin=margin_t)
    dr = develop.run(pj)
    loan_land, loan_build = dr.land * land_ltv, (dr.construction + dr.soft) * build_ltv
    floors_est = int(round(far * (1 + bonus / 100) / coverage))
    loan_box.caption(T("dev_loan_line", l=money(loan_land), b=money(loan_build), t=money(loan_land + loan_build)))
    max_land = develop.max_land_ppp(pj)
    be0 = develop.breakeven_sale_ppp(pj, 0.0)
    be_m = develop.breakeven_sale_ppp(pj, margin_t)

    st.markdown(f"#### {T('answers')}")
    st.info(T("dev_summary", m=pct(margin_t, 0), v=per_ping(max_land), tot=money((max_land or 0) * site),
              ask=per_ping(pj.land_ppp), p=signed(dr.profit), pm=pct(dr.margin), a=pct(dr.irr), be=per_ping(be0)))
    k = st.columns(3)
    gap = (pj.land_ppp / max_land - 1) if max_land else None
    card(k[0], T("dev_q_land"), per_ping(max_land),
         T("dev_q_land_sub", tot=money((max_land or 0) * site), ask=per_ping(pj.land_ppp),
           d=f"{gap * 100:+.0f}%" if gap is not None else "–", med=per_ping(land_med)),
         "green" if gap is not None and gap <= 0 else "red")
    card(k[1], T("dev_q_size"), money(dr.revenue),
         T("dev_q_size_sub", f=f"{dr.floor_area:,.0f}", s=f"{dr.saleable:,.0f}", b=f"{dr.built:,.0f}", n=int(parking),
           fl=floors_est, p=T(f"prod_{product}")))
    card(k[2], T("dev_q_profit"), signed(dr.profit), T("dev_q_profit_sub", m=pct(dr.margin), a=pct(dr.irr)),
         "green" if dr.profit >= 0 else "red")
    k = st.columns(3)
    card(k[0], T("dev_q_be"), per_ping(be0), T("dev_q_be_sub", m=pct(margin_t, 0), v=per_ping(be_m), pre=per_ping(pre_ppp)))
    card(k[1], T("dev_q_cash"), money(dr.equity_peak),
         T("dev_q_cash_sub", t=money(dr.land + dr.land_costs + dr.construction + dr.soft)))
    card(k[2], T("dev_q_time"), years_txt(int(permit) + int(build_y)),
         T("dev_q_time_sub", p=int(permit), b=int(build_y), i=money(dr.interest)))

    with st.expander(T("dev_breakdown")):
        parts = [(T("dev_b_rev"), dr.revenue), (T("dev_b_land"), -dr.land), (T("dev_b_land_costs"), -dr.land_costs),
                 (T("dev_b_build"), -dr.construction), (T("dev_b_soft"), -dr.soft), (T("dev_b_selling"), -dr.selling),
                 (T("dev_b_interest"), -dr.interest), (T("dev_b_profit"), dr.profit)]
        st.dataframe(pd.DataFrame({T("dev_b_item"): [a_ for a_, _ in parts],
                                   T("dev_b_amount"): [b_ / 1e4 for _, b_ in parts],
                                   T("dev_b_share"): [abs(b_) / dr.revenue if dr.revenue else 0 for _, b_ in parts]})
                     .style.format({T("dev_b_amount"): "{:,.0f}", T("dev_b_share"): "{:.1%}"}),
                     hide_index=True, width="stretch")
        st.markdown(f"**{T('dev_sens')}**")
        sale_steps, cost_steps = [-0.1, -0.05, 0, 0.05, 0.1], [-0.1, 0, 0.1]
        grid = pd.DataFrame(
            [[develop.run(replace(pj, sale_ppp=pj.sale_ppp * (1 + a_), build_ppp=pj.build_ppp * (1 + b_))).margin
              for b_ in cost_steps] for a_ in sale_steps],
            index=[per_ping(pj.sale_ppp * (1 + a_)) for a_ in sale_steps],
            columns=[T("dev_cost_col", v=wan(pj.build_ppp * (1 + b_))) for b_ in cost_steps])
        st.dataframe(grid.map(lambda v: pct(v)), width="stretch")
        st.markdown(f"**{T('dev_cf')}**")
        st.dataframe(pd.DataFrame({T("t_year"): [T("year_n", n=i) if i else T("year_0") for i in range(len(dr.cfs))],
                                   T("redev_cf"): [c_ / 1e4 for c_ in dr.cfs]})
                     .style.format({T("redev_cf"): "{:,.0f}"}), hide_index=True, width="stretch")
    with st.expander(T("limits")):
        for line_ in LIMITS[lang] + [T("dev_limit")]:
            st.markdown(f"- {line_}")
    st.stop()

# ---------------------------------------------------------------- the property and its market
here_s, here_r = C.same_building(sales, addr), C.same_building(rents, addr)
facts = C.building_facts(here_s, here_r)
TYPES = ["highrise", "midrise", "walkup", "studio"]
u1, u2, _ = st.columns([1, 1, 1])
if asset == "flat":
    floors_guess = facts.get("floors", 12)
    default_cls = "walkup" if mode == "redev" else (
        "highrise" if floors_guess >= 11 else "midrise" if floors_guess > 5 else "walkup")
    guess = facts.get("class") if facts.get("class") in TYPES else default_cls
    cls = u1.selectbox(T("unit_type"), TYPES, index=TYPES.index(guess), format_func=lambda k: T(f"t_{k}"))
    sizes = here_s["ping"] if not here_s.empty else pd.Series(dtype=float)
    ping = u2.number_input(T("ping_old") if mode == "redev" else T("ping"), 3.0, 500.0,
                           float(round(sizes.median(), 1)) if len(sizes) else 30.0, 0.5, help=T("ping_help"))
else:
    cls = asset
    ping = u1.number_input(T("ping_lettable") if mode == "commercial" else T("ping"), 3.0, 5000.0,
                           {"house": 40.0, "shop": 25.0, "office": 60.0}[asset], 0.5, help=T("ping_help"))

summary_box = st.container()                       # filled once the comparables are chosen
unit_s, unit_r = C.same_unit(sales, addr), C.same_unit(rents, addr)
sale_auto = C.select(sales, addr, cls, "ntd_ping", ping)
rent_auto = C.select(rents, addr, cls, "ntd_ping_month", ping)


def fmt_int(v):
    return "" if v is None or pd.isna(v) else f"{v:,.0f}"


def sales_table(d: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        T("h_date"): d["date"].dt.date, T("h_addr"): d["address"], T("h_type"): d["type"],
        T("h_ping"): d["ping"].round(1), T("h_total"): d["price"].map(fmt_int),
        T("h_park"): (d["price"] - d["price_ex_park"]).map(lambda v: fmt_int(v) if v else ""),
        T("h_ppp"): (d["ntd_ping"] / 1e4).round(1), T("h_note"): d["note"],
    })


def leases_table(d: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        T("h_date"): d["date"].dt.date, T("h_addr"): d["address"], T("h_type"): d["type"],
        T("h_ping"): d["ping"].round(1), T("h_rent"): d["rent"].map(fmt_int),
        T("h_rpp"): d["ntd_ping_month"].round(0), T("h_furn"): d["furnished"].map(lambda v: "✓" if v else ""),
    })


def describe(c: C.Comps, fmt) -> None:
    if not c.n:
        st.write(T("no_comps"))
        return
    st.metric("median", fmt(c.median()), label_visibility="collapsed")
    q1, q3 = c.quartiles()
    d0, d1 = c.records["date"].min(), c.records["date"].max()
    st.caption(T("median_of", lvl=T(f"lvl_{c.level}"), n=c.n,
                 d0=d0.date() if pd.notna(d0) else "–", d1=d1.date() if pd.notna(d1) else "–",
                 q=f"{fmt(q1)} – {fmt(q3)}"))
    v, n = c.last_12m()
    if n:
        st.caption(T("last12", v=fmt(v), n=n))


with st.expander(T("details")):
    st.caption(f"{county_label} · " + T("seasons_used", s=" ＋ ".join(cov) or "–"))
    if facts:
        st.markdown(T("bf_line", n=facts["n_records"], t=facts.get("type", "–"),
                      y=facts.get("year_built", "–"), f=facts.get("floors", "–")))
    else:
        st.caption(T("bf_none"))
    tabs = st.tabs([T("hist_unit"), T("hist_bsales", n=len(here_s)), T("hist_bleases", n=len(here_r))])
    with tabs[0]:
        if addr.floor is None:
            st.caption(T("hist_need_floor"))
        elif unit_s.empty and unit_r.empty:
            st.caption(T("hist_none_unit", k=n_seasons))
        if not unit_s.empty:
            st.dataframe(sales_table(unit_s), hide_index=True, width="stretch")
        if not unit_r.empty:
            st.dataframe(leases_table(unit_r), hide_index=True, width="stretch")
    with tabs[1]:
        if here_s.empty:
            st.caption(T("bf_none"))
        else:
            st.caption(T("hist_note"))
            st.dataframe(sales_table(here_s), hide_index=True, width="stretch")
    with tabs[2]:
        if here_r.empty:
            st.caption(T("bf_none"))
        else:
            st.dataframe(leases_table(here_r), hide_index=True, width="stretch")

    st.divider()
    scopes = ["auto"] + [lv for lv in C.LEVELS if lv != "lane" or addr.lane_key]
    scope = st.radio(T("scope"), scopes, horizontal=True, format_func=lambda lv: T("scope_auto") if lv == "auto" else
                     T("scope_opt", lvl=T(f"lvl_{lv}"), s=sale_auto.counts.get(lv, 0), r=rent_auto.counts.get(lv, 0)))
    sale_c = sale_auto if scope == "auto" else C.select(sales, addr, cls, "ntd_ping", ping, level=scope)
    rent_c = rent_auto if scope == "auto" else C.select(rents, addr, cls, "ntd_ping_month", ping, level=scope)
    m1, m2 = st.columns(2)
    with m1:
        st.markdown(f"**{T('comps_sales')}**")
        describe(sale_c, per_ping)
    with m2:
        st.markdown(f"**{T('comps_rent')}**")
        describe(rent_c, rent_pp)
    st.caption(T("excl_note"))

    ppp_market = sale_c.median()
    if sale_c.n:
        cols_zh = {"date": "日期", "address": "門牌", "type": "建物型態", "floor": "樓層", "ping": "坪",
                   "price_ex_park": "總價（元，不含車位）", "ntd_ping": "單價（元/坪）"}
        cols_en = {"date": "Date", "address": "Address", "type": "Type", "floor": "Floor", "ping": "Ping",
                   "price_ex_park": "Price NT$ (excl. parking)", "ntd_ping": "NT$/ping"}
        names = cols_zh if lang == "zh" else cols_en
        tbl = sale_c.records[list(names)].rename(columns=names).copy()
        tbl.insert(0, T("use"), True)
        st.markdown(f"**{T('comps_pick')}**")
        edited = st.data_editor(tbl, hide_index=True, width="stretch", disabled=list(tbl.columns[1:]),
                                column_config={names["ntd_ping"]: st.column_config.NumberColumn(format="%d"),
                                               names["price_ex_park"]: st.column_config.NumberColumn(format="%d"),
                                               names["ping"]: st.column_config.NumberColumn(format="%.1f")})
        kept = sale_c.records[edited[T("use")].to_numpy()]
        if len(kept) and len(kept) < sale_c.n:
            ppp_market = float(kept["ntd_ping"].median())
            st.caption(T("comps_used", k=len(kept), n=sale_c.n))
        comps_export = tbl[edited[T("use")].to_numpy()].drop(columns=[T("use")])
    else:
        comps_export = pd.DataFrame()

    st.divider()
    st.caption(T("override"))
    c1, c2 = st.columns(2)
    ppp = c1.number_input(T("market_ppp"), 10_000, 10_000_000, int(round(ppp_market or 500_000, -3)), 10_000)
    rent_ppp = c2.number_input(T("market_rent"), 100, 20_000, int(round(rent_c.median() or 1_000, -1)), 10)

market_value = ppp * ping
with summary_box:
    bits = [T("sum_sale", v=per_ping(ppp), lvl=T(f"lvl_{sale_c.level}"), n=sale_c.n)]
    bits.append(T("sum_rent", v=rent_pp(rent_ppp), lvl=T(f"lvl_{rent_c.level}"), n=rent_c.n))
    if not unit_s.empty:
        last = unit_s.iloc[0]
        bits.append(T("sum_last", d=last["date"].date(), p=money(last["price"])))
    st.markdown("📍 " + " · ".join(bits))
    st.caption(T("sum_value", v=money(market_value), r=money(rent_ppp * ping, full=True)) + " " + T("details_hint"))

residential = asset in ("flat", "house")
mv_wan = int(round(market_value / 1e4))


# ================================================================ redevelopment
if mode == "redev":
    new = sales[(sales["year_built"] >= pd.Timestamp.now().year - 5)] if sales is not None and not sales.empty else sales
    new_c = C.select(new, addr, "highrise", "ntd_ping", 30.0, level="district")
    new_ppp_default = new_c.median() or ppp * 1.6

    st.markdown(f"#### {T('your_terms')}")
    with st.container(border=True):
        price_wan = st.slider(T("redev_price"), max(10, int(mv_wan * 0.5)), max(20, int(mv_wan * 1.5)), mv_wan, 10,
                              format=wan_fmt, help=T("price_help"), key="price")
        # Zoning decides how much can be rebuilt; the owner receives a share of the new saleable area.
        land_default = None
        if "land_ping" in unit_s and unit_s["land_ping"].notna().any():
            land_default = float(unit_s["land_ping"].dropna().iloc[0])
        elif "land_ping" in here_s and here_s["land_ping"].notna().any():
            land_default = float((here_s["land_ping"] / here_s["ping"]).median() * ping)
        r0_ = st.columns(4)
        land_share = r0_[0].number_input(T("redev_land"), 0.5, 10_000.0, round(land_default or ping * 0.4, 1), 0.5,
                                         help=T("redev_land_help"))
        zone = r0_[1].radio(T("dev_zone"), ["住", "商"], horizontal=True, format_func=lambda z: T(f"zone_{z}"))
        far = r0_[2].number_input(T("dev_far"), 20, 2000, 225 if zone == "住" else 560, 5, help=T("dev_far_help"))
        coverage = r0_[3].number_input(T("dev_coverage"), 10, 100, 45 if zone == "住" else 70, 5, help=T("dev_coverage_help"))
        r1_ = st.columns(3)
        bonus = r1_[0].slider(T("dev_bonus"), 0, 100, 20, 5, format="%d%%", help=T("redev_bonus_help"))
        owner_share = r1_[1].slider(T("redev_share"), 20, 80, 50, 1, format="%d%%", help=T("redev_share_help"))
        sale_ratio_r = 1.65
        new_ping = land_share * far / 100 * (1 + bonus / 100) * sale_ratio_r * owner_share / 100
        r1_[2].metric(T("redev_new_ping"), f"{new_ping:,.1f} 坪" if lang == "zh" else f"{new_ping:,.1f} ping",
                      help=T("redev_new_ping_calc"))
        st.caption(T("redev_calc_line", l=f"{land_share:,.1f}", f=far, b=bonus, s=sale_ratio_r, o=owner_share,
                     n=f"{new_ping:,.1f}", fl=int(round(far * (1 + bonus / 100) / coverage)), old=f"{ping:,.1f}"))
        r1 = st.columns(2)
        new_ppp = r1[0].number_input(T("redev_new_ppp"), 100_000, 10_000_000, int(round(new_ppp_default, -4)), 10_000,
                                     help=T("redev_new_ppp_help", v=per_ping(new_c.median()), n=new_c.n))
        wait = r1[1].slider(T("redev_wait"), 1, 15, 6, 1, format=yr_fmt, help=T("redev_wait_help"))
        r2 = st.columns(2)
        down = r2[0].slider(T("down_pct"), 10, 100, 50, 5, format="%d%%", help=T("redev_down_help"))
        rate = r2[1].number_input(T("rate"), 0.0, 15.0, 2.5, 0.05, format="%.2f") / 100
    with st.expander(T("more")):
        st.caption(T("more_note"))
        d_ = st.columns(3)
        parking = d_[0].number_input(T("redev_parking"), 0, 10, 0, 1)
        parking_price = d_[1].number_input(T("redev_parking_price"), 0, 20_000_000, 2_000_000, 100_000,
                                           disabled=parking == 0)
        e = st.columns(3)
        hold_cost = e[0].number_input(T("redev_hold"), 0, 10_000_000, 30_000, 5_000, help=T("redev_hold_help"))
        subsidy = e[1].number_input(T("redev_subsidy"), 0, 1_000_000, 0, 1_000, help=T("redev_subsidy_help"))
        top_up = e[2].number_input(T("redev_topup"), 0, 100_000_000, 0, 100_000, help=T("redev_topup_help"))
        f = st.columns(3)
        rent_years = f[0].slider(T("redev_rent_years"), 0, 10, 2, 1, format=yr_fmt, help=T("redev_rent_years_help"))
        old_rent = f[1].number_input(T("redev_old_rent"), 0, 1_000_000, int(round(rent_ppp * ping * 0.9, -2)), 500)
        target = f[2].slider(T("target"), 0.0, 20.0, 6.0, 0.5, format="%.1f%%") / 100
        g = st.columns(3)
        acq = g[0].number_input(T("acq"), 0.0, 10.0, rules.ACQ_COSTS * 100, 0.25, help=T("acq_help")) / 100
        sell = g[1].number_input(T("sell"), 0.0, 10.0, rules.SELLING_COSTS * 100, 0.25, help=T("sell_help")) / 100
        owners = ["individual", "company", "none"]
        owner = g[2].selectbox(T("owner"), owners, format_func=lambda k: T(f"ow_{k}"))

    price_in = price_wan * 1e4
    rd = redevelop.Redev(price=price_in, acq_costs=acq, ltv=1 - down / 100, rate=rate, wait=int(wait),
                         hold_cost=hold_cost, rent_subsidy=subsidy * 12, old_rent=old_rent * 12,
                         rent_years=min(int(rent_years), int(wait)), new_ping=new_ping, new_ppp=new_ppp,
                         parking=int(parking), parking_price=parking_price, cash_top_up=top_up,
                         selling_costs=sell, owner=owner, target=target)
    rr = redevelop.run(rd)
    be = redevelop.breakeven_ppp(rd)
    be_t = redevelop.breakeven_ppp(rd, target)

    st.markdown(f"#### {T('answers')}")
    st.info(T("redev_summary", c=money(rr.equity), w=int(wait), v=money(rr.new_value), p=signed(rr.profit),
              a=pct(rr.irr), be=per_ping(be)))
    k = st.columns(4)
    card(k[0], T("q_cash"), money(rr.equity),
         T("redev_cash_sub", d=money(price_in * (1 - rd.ltv)), f=money(price_in * acq), t=money(top_up)))
    card(k[1], T("redev_q_value"), money(rr.new_value),
         T("redev_value_sub", n=f"{new_ping:,.1f}", p=per_ping(new_ppp), k=int(parking)))
    card(k[2], T("q_profit_redev"), signed(rr.profit), T("q_profit_sub", a=pct(rr.irr), n=int(wait)),
         "green" if rr.profit >= 0 else "red")
    card(k[3], T("redev_q_be"), per_ping(be), T("redev_be_sub", t=pct(target), v=per_ping(be_t)))
    if new_c.n:
        (st.success if new_ppp >= (be_t or 0) else st.warning)(
            T("redev_vs_new", v=per_ping(new_c.median()), n=new_c.n, be=per_ping(be_t), t=pct(target)))
    else:
        st.caption(T("redev_no_new"))

    with st.expander(T("yearly")):
        names = ([T("t_year"), T("redev_cf")])
        tbl = pd.DataFrame({T("t_year"): [T("year_n", n=i) if i else T("year_0") for i in range(len(rr.cfs))],
                            T("redev_cf"): [c / 1e4 for c in rr.cfs]})
        st.dataframe(tbl.style.format({T("redev_cf"): "{:,.1f}"}), hide_index=True, width="stretch")
        x = st.columns(4)
        x[0].metric(T("x_sale"), money(rr.new_value))
        x[1].metric(T("redev_x_costs"), "−" + money(rr.new_value - rr.sale_net + rr.tax))
        x[2].metric(T("redev_x_interest"), "−" + money(rr.interest))
        x[3].metric(T("redev_x_wait"), ("−" if rr.waiting_cost >= 0 else "+") + money(abs(rr.waiting_cost)))
    with st.expander(T("limits")):
        for line_ in LIMITS[lang] + [T("redev_limit")]:
            st.markdown(f"- {line_}")
    st.stop()


# ================================================================ buy to let / live in / commercial
home, commercial = mode == "home", mode == "commercial"
st.markdown(f"#### {T('your_terms')}")
with st.container(border=True):
    price_wan = st.slider(T("price"), max(10, int(mv_wan * 0.5)), max(20, int(mv_wan * 1.5)), mv_wan, 10,
                          format=wan_fmt, help=T("price_help"), key="price")
    price_in = price_wan * 1e4
    a = st.columns(3)
    down = a[0].slider(T("down_pct"), 10, 100, int(round((1 - prof.ltv) * 100)), 5, format="%d%%")
    ltv_in = 1 - down / 100
    rate = a[1].number_input(T("rate"), 0.0, 15.0, prof.rate * 100, 0.05, format="%.2f") / 100
    hold = a[2].slider(T("hold_home" if home else "hold"), 1, 30, prof.hold, 1, format=yr_fmt)

    # Income side: rent, vacancy and how much the property may gain in value.
    b = st.columns(3)
    if commercial:
        rent_ppp_in = b[0].number_input(T("rent_ppp_in"), 100, 20_000, int(rent_ppp), 10)
        rent_month = rent_ppp_in * ping
    else:
        rent_month = b[0].number_input(T("rent_saved" if home else "rent_month"), 1_000, 10_000_000,
                                       int(round(rent_ppp * ping, -2)), 500, key="rent",
                                       help=T("rent_saved_help") if home else None)
    let = not home and not commercial                 # buy to let: vacancy and fee are set under "more"
    vacancy = 0.0 if home else 0.04
    if commercial:
        vacancy = b[1].slider(T("vacancy_pct"), 0, 50, 5, 1, format="%d%%", help=T("vacancy_help")) / 100
    price_growth = b[2 if commercial else 1].slider(T("uplift" if commercial else "price_growth"), -5.0, 8.0, 1.0, 0.5,
                                              format="%+.1f%%", help=T("growth_help")) / 100

    # Cost side: refurbishment up front, taxes and the building's management fee every year.
    c = st.columns(3)
    capex = c[0].number_input(T("capex_in"), 0, 1_000_000_000, 0, 50_000, help=T("capex_help"))
    tax_rate = 0.0007 if home else rules.HOLDING_TAX_RATE["residential" if residential else "commercial"]
    taxes = c[1].number_input(T("taxes_year"), 0, 100_000_000, int(round(market_value * tax_rate, -2)), 1_000,
                              help=T("taxes_help"))
    fee_ppp = {"flat": 80, "house": 0, "shop": 50, "office": 100}[asset]
    mgmt_default = int(round(fee_ppp * ping, -2))
    mgmt = mgmt_default if let else c[2].number_input(T("mgmt_month"), 0, 10_000_000, mgmt_default, 100, help=T("mgmt_help"))
    loan_line = st.empty()

    # 新青安: owner-occupiers only.
    qa_cap, qa_problems, use_qa = 0.0, [], False
    age, income, owns, qa_term = 30, 0, False, rules.QINGAN_TERM
    if home:
        use_qa = st.checkbox(T("qa_use"), value=False)
        if use_qa:
            st.caption(T("qa_head"))
            q1 = st.columns(3)
            household = q1[0].selectbox(T("qa_household"), list(rules.QINGAN_CAP), format_func=lambda k: T(f"qa_{k}"))
            age = q1[1].number_input(T("qa_age_in"), 18, 80, 30)
            income = q1[2].number_input(T("qa_income_in"), 0, 100_000_000, 1_000_000, 50_000)
            owns = st.checkbox(T("qa_owns_in"), value=False)
            qa_term = max(1, min(rules.QINGAN_TERM, rules.QINGAN_AGE_PLUS_TERM - int(age)))
            qa_problems = rules.qingan_problems(addr.county, price_in, int(age), income, owns, qa_term)
            if qa_problems:
                st.error(T("qa_not_eligible") + " " + " ".join(
                    T(k, cap=money(rules.qingan_price_cap(addr.county))) if k == "qa_price" else T(k) for k in qa_problems))
            if not [k for k in qa_problems if k != "qa_price"]:      # a lower price could still qualify
                qa_cap = float(rules.QINGAN_CAP[household])

with st.expander(T("more")):
    st.caption(T("more_note"))
    e = st.columns(4)
    term = e[0].selectbox(T("term"), [20, 30, 40], index=[20, 30, 40].index(prof.term) if prof.term in (20, 30, 40) else 1,
                          format_func=lambda v: f"{v} 年" if lang == "zh" else f"{v} years")
    no_grace = prof.buyer in ("second", "third", "company")          # Central Bank: no grace period
    grace = e[1].slider(T("grace"), 0, 5, 0, 1, disabled=no_grace, help=T("grace_none") if no_grace else T("grace_help"))
    target = e[2].slider(T("alt_return" if home else "target"), 0.0, 15.0, prof.target_irr * 100, 0.5, format="%.1f%%",
                         help=T("alt_help") if home else T("target_help")) / 100
    rent_growth = e[3].slider(T("rent_growth"), -3.0, 5.0, 1.0, 0.25, format="%+.2f%%") / 100
    if let:
        v_ = st.columns(4)
        vacancy = v_[0].slider(T("vacancy_pct"), 0, 50, 4, 1, format="%d%%", help=T("vacancy_help")) / 100
        mgmt = v_[1].number_input(T("mgmt_month"), 0, 10_000_000, mgmt_default, 100, help=T("mgmt_help"))
    g = st.columns(4)
    maint = g[0].number_input(T("maint"), 0.0, 30.0, 0.0 if home else 3.0, 1.0) / 100
    agency = 0.0 if home else g[1].number_input(T("agency"), 0.0, 20.0, 0.0, 1.0) / 100
    acq = g[2].number_input(T("acq"), 0.0, 10.0, rules.ACQ_COSTS * 100, 0.25, help=T("acq_help")) / 100
    sell = g[3].number_input(T("sell"), 0.0, 10.0, rules.SELLING_COSTS * 100, 0.25, help=T("sell_help")) / 100
    h = st.columns(4)
    owners = ["selfuse", "individual", "none"] if home else ["individual", "company", "none"]
    owner = h[0].selectbox(T("owner"), owners, index=owners.index(prof.owner), format_func=lambda k: T(f"ow_{k}"))
    exit_mode = h[1].radio(T("exit_mode"), ["growth", "yield"],
                           format_func=lambda k: T("em_growth" if k == "growth" else "em_yield"))
    exit_yield = h[2].number_input(T("exit_yield"), 0.5, 15.0, 4.0 if commercial else 2.0, 0.1,
                                   disabled=exit_mode != "yield") / 100
hold_cost = taxes


def ltv_for(price: float) -> float:
    cap, _ = rules.ltv_cap(prof.buyer, addr.county, price, residential)
    return min(ltv_in, cap) if cap is not None else ltv_in


p = Property(ping=ping, rent_month=rent_month, holding_tax=taxes, insurance=0, mgmt_fee_month=mgmt,
             market_value=market_value)
s = Scenario(price=price_in, acq_costs=acq, target_irr=target, hold=int(hold), ltv=ltv_in, rate=rate, term=int(term),
             rent_growth=rent_growth, vacancy=vacancy, maintenance=maint, agency_fee=agency, exit_mode=exit_mode,
             price_growth=price_growth, exit_yield=exit_yield, selling_costs=sell, owner=owner, capex=capex,
             bank_grace=int(grace), qingan_cap=qa_cap, qingan_grace=int(grace), qingan_term=qa_term)


def scenario_for(price: float) -> Scenario:
    """The scenario at another price: loan caps and 新青安 eligibility follow the price."""
    ok = use_qa and not rules.qingan_problems(addr.county, price, int(age), income, owns, qa_term)
    return replace(s, price=price, ltv=ltv_for(price), qingan_cap=qa_cap if (ok and qa_cap) else 0.0)


s = scenario_for(price_in)
res = engine.run(p, s)
line = T("loan_line", d=money(res.equity), l=money(res.loan),
         m=money(res.monthly_by_year[0] if res.monthly_by_year else 0, full=True))
if res.loan_qingan:
    line = T("qa_split", l=money(res.loan), q=money(res.loan_qingan), b=money(res.loan - res.loan_qingan),
             r=pct(rate, 2)) + "  \n" + line
loan_line.caption(line)
cap, why = rules.ltv_cap(prof.buyer, addr.county, s.price, residential)
if cap is not None and ltv_in > cap + 1e-9:
    extra = {"th": money(rules.high_price_threshold(addr.county))} if why == "high_price" else {}
    st.warning(T("ltv_capped", c=pct(cap, 0), why=T(f"why_{why}", **extra)))

# ---------------------------------------------------------------- answers
net_profit = sum(res.levered_cf)                    # all cash in and out, incl. the down payment
cash_in = res.equity + s.capex
r0 = res.rows[0]
pays = res.monthly_by_year
pay0 = pays[0] if pays else 0.0
costs_m = (r0.opex) / 12
monthly = (r0.noi - res.debt_service) / 12
back_sale, back_cash = engine.payback_years(p, s)
mp = engine.max_price_for_target(p, s, scenario_for=scenario_for)
diff = price_in / market_value - 1 if market_value else 0
diff_txt = f"{'+' if diff >= 0 else ''}{diff * 100:.1f}%"
jump = next((i for i in range(1, len(pays)) if pays[i] > pays[i - 1] * 1.2), None)
sale_net = res.exit_value - res.selling_costs
take_home = sale_net - res.exit_tax - res.loan_balance_exit

st.markdown(f"#### {T('answers')}")
if home:
    extra_m = pay0 + costs_m - rent_month
    fv = res.npv * (1 + target) ** int(hold)              # buying vs renting, in money of year N
    st.info(T("home_summary", c=money(cash_in), m=money(pay0, full=True), d=money(abs(extra_m), full=True),
              more=T("more_w") if extra_m >= 0 else T("less_w"), n=int(hold),
              v=money(abs(fv)), better=T("better_w") if fv >= 0 else T("worse_w")))
    k = st.columns(4)
    card(k[0], T("q_cash"), money(cash_in), T("q_cash_sub", d=money(price_in - res.loan), f=money(res.total_cost - price_in), r=money(capex)))
    after = pays[jump] if jump is not None else None
    card(k[1], T("q_pay"), money(pay0, full=True),
         T("q_pay_jump", y=jump + 1, m=money(after, full=True)) if jump is not None else T("q_pay_flat", n=int(term)))
    card(k[2], T("q_vs_rent"), ("+" if extra_m >= 0 else "−") + money(abs(extra_m), full=True),
         T("q_vs_rent_sub", m=money(pay0, full=True), c=money(costs_m, full=True), r=money(rent_month, full=True)),
         "red" if extra_m > 0 else "green")
    card(k[3], T("q_buy_vs_rent", n=int(hold)), ("+" if fv >= 0 else "−") + money(abs(fv)),
         T("q_buy_vs_rent_sub", t=pct(target)), "green" if fv >= 0 else "red")
elif commercial:
    noi = r0.noi
    be_rent = engine.breakeven_rent_month(p, s) / ping
    tgt_rent = engine.rent_for_target(p, s)
    up_value = 100 * 12 * ping * (1 - vacancy) * (1 - maint - agency) / max(res.net_initial_yield, 1e-6)
    st.info(T("com_summary", c=money(cash_in), noi=money(noi), y=pct(res.net_initial_yield, 2),
              m=signed(monthly, True), b=years_txt(back_sale), n=int(hold), p=signed(net_profit), be=rent_pp(be_rent)))
    k = st.columns(3)
    card(k[0], T("q_cash"), money(cash_in), T("q_cash_sub", d=money(price_in - res.loan), f=money(res.total_cost - price_in), r=money(capex)))
    card(k[1], T("q_noi"), money(noi), T("q_noi_sub", y=pct(res.net_initial_yield, 2), g=pct(res.gross_yield, 2)))
    card(k[2], T("q_month"), signed(monthly, True),
         T("q_month_sub", r=money(r0.egi / 12, full=True), m=money(res.debt_service / 12, full=True),
           c=money(costs_m, full=True), pr=money((res.debt_service - res.interest_by_year[0]) / 12, full=True)), "green" if monthly >= 0 else "red")
    k = st.columns(3)
    card(k[0], T("q_payback"), years_txt(back_sale), T("q_payback_sub", c=years_txt(back_cash)))
    card(k[1], T("q_profit", n=int(hold)), signed(net_profit), T("q_profit_sub", a=pct(res.levered_irr), n=int(hold)),
         "green" if net_profit >= 0 else "red")
    card(k[2], T("q_be_rent"), rent_pp(be_rent),
         T("q_be_rent_sub", now=rent_pp(rent_month / ping), t=pct(target), v=rent_pp(tgt_rent / ping) if tgt_rent else "–"))
    st.caption(T("q_uplift", v=money(up_value), y=pct(res.net_initial_yield, 2)))
else:
    st.info(T("rent_summary", c=money(cash_in), m=signed(monthly, True), b=years_txt(back_sale), n=int(hold),
              p=signed(net_profit), a=pct(res.levered_irr)))
    k = st.columns(3)
    card(k[0], T("q_cash"), money(cash_in), T("q_cash_sub", d=money(price_in - res.loan), f=money(res.total_cost - price_in), r=money(capex)))
    card(k[1], T("q_month"), signed(monthly, True),
         T("q_month_sub", r=money(r0.egi / 12, full=True), m=money(res.debt_service / 12, full=True),
           c=money(costs_m, full=True), pr=money((res.debt_service - res.interest_by_year[0]) / 12, full=True)), "green" if monthly >= 0 else "red")
    card(k[2], T("q_payback"), years_txt(back_sale), T("q_payback_sub", c=years_txt(back_cash)))
    k = st.columns(3)
    card(k[0], T("q_profit", n=int(hold)), signed(net_profit), T("q_profit_sub", a=pct(res.levered_irr), n=int(hold)),
         "green" if net_profit >= 0 else "red")
    card(k[1], T("q_yield"), pct(res.gross_yield, 2), T("q_yield_sub", n=pct(res.net_initial_yield, 2)))
    card(k[2], T("q_price"), diff_txt, T("q_price_sub", v=per_ping(ppp), p=per_ping(price_in / ping)),
         "red" if diff > 0.05 else "green" if diff < -0.05 else None)

if mp is None:
    st.warning(T("home_max_none" if home else "max_none", t=pct(target)))
else:
    (st.success if mp >= price_in else st.warning)(
        T("home_max" if home else "max_info", t=pct(target), p=money(mp), ppp=per_ping(mp / ping)))
if jump is not None and not home:
    st.warning(T("pay_jump", y=jump + 1, a=money(pays[jump - 1], full=True), b=money(pays[jump], full=True)))

# ---------------------------------------------------------------- details on demand
years = [r.year for r in res.rows]
cum_cf, run_cf = [], 0.0
for r in res.rows:
    run_cf += r.noi - r.debt_service - r.capex
    cum_cf.append(run_cf)
equity_path = [v - b_ + c for v, b_, c in zip(res.value_by_year, res.balance_by_year, cum_cf)]
with st.expander(T("yearly")):
    st.markdown(f"**{T('chart_wealth')}**")
    wealth = pd.DataFrame({T("s_value"): [v / 1e4 for v in res.value_by_year],
                           T("s_loan"): [b_ / 1e4 for b_ in res.balance_by_year],
                           T("s_equity"): [e_ / 1e4 for e_ in equity_path]},
                          index=[str(y) for y in years])
    st.line_chart(wealth, color=["#1f2937", "#dc2626", "#16a34a"], height=280,
                  y_label="萬元" if lang == "zh" else "NT$10k")
    st.markdown(f"**{T('settle')}**")
    x = st.columns(4)
    x[0].metric(T("x_sale"), money(res.exit_value))
    x[1].metric(T("x_loan"), "−" + money(res.loan_balance_exit))
    x[2].metric(T("x_costs"), "−" + money(res.selling_costs + res.exit_tax))
    x[3].metric(T("x_take"), money(take_home))
    rows_tbl = pd.DataFrame({
        T("t_year"): [T("year_n", n=i + 1) for i in range(len(years))],
        T("s_value"): [v / 1e4 for v in res.value_by_year],
        T("t_balance"): [b_ / 1e4 for b_ in res.balance_by_year],
        T("t_paid"): [r.debt_service / 1e4 for r in res.rows],
        T("t_interest"): [i / 1e4 for i in res.interest_by_year],
        T("t_cash"): [(r.noi - r.debt_service - r.capex) / 1e4 for r in res.rows],
        T("s_equity"): [e_ / 1e4 for e_ in equity_path],
    })
    st.dataframe(rows_tbl.style.format({c: "{:,.1f}" for c in rows_tbl.columns[1:]}), hide_index=True, width="stretch")

cf_names = (["年度", "省下的房租" if home else "租金收入", "空置率", "有效收入", "費用", "淨營運收入", "房貸支出", "裝修", "權益現金流"]
            if lang == "zh" else
            ["Year", "Rent", "Vacancy", "Collected", "Costs", "NOI", "Debt service", "Capex", "Equity cash flow"])
cf = pd.DataFrame([[r.year, r.gpr, r.vacancy, r.egi, r.opex, r.noi, r.debt_service, r.capex, r.cf_equity]
                   for r in res.rows], columns=cf_names)
steps = [-0.1, -0.05, 0, 0.05, 0.1]
prices = [s.price * (1 + d) for d in steps]
if exit_mode == "growth":
    axis = [price_growth + d for d in (-0.02, -0.01, 0, 0.01, 0.02)]
    label = T("em_growth")
else:
    axis = [exit_yield + d for d in (-0.005, -0.0025, 0, 0.0025, 0.005)]
    label = T("em_yield")
grid = engine.sensitivity(p, s, prices, axis, scenario_for=scenario_for)
sens = pd.DataFrame(grid, index=[money(x_) for x_ in prices], columns=[pct(a_, 2) for a_ in axis])
with st.expander(T("pro")):
    k = st.columns(4)
    k[0].metric(T("uirr"), pct(res.unlevered_irr))
    k[1].metric(T("home_irr" if home else "lirr"), pct(res.levered_irr))
    k[2].metric(T("em"), f"{res.equity_multiple:.2f}x")
    k[3].metric(T("npv", t=pct(target)), money(res.npv))
    k = st.columns(4)
    k[0].metric(T("niy"), pct(res.net_initial_yield, 2))
    k[1].metric(T("dscr"), f"{res.dscr:.2f}x" if res.dscr else "–")
    k[2].metric(T("coc"), pct(res.cash_on_cash))
    k[3].metric(T("gross"), pct(res.gross_yield, 2))
    st.markdown(f"**{T('cf')}**")
    st.dataframe(cf.style.format({c: "{:,.0f}" for c in cf_names[1:] if c not in ("空置率", "Vacancy")}
                                 | {cf_names[2]: "{:.0%}"}), hide_index=True, width="stretch")
    st.markdown(f"**{T('sens', x=label)}**")
    st.dataframe(sens.map(lambda v: pct(v) if v is not None else "n/a"), width="stretch")
    inputs = {
        T("address"): (addr.label, None), T("asset"): (T(ASSETS[asset]), None), "Ping": (ping, "0.0"),
        T("market_ppp"): (ppp, report.NTD), T("market_rent"): (rent_ppp, report.NTD),
        T("rent_month"): (rent_month, report.NTD),
        T("price"): (s.price, report.NTD), T("ltv"): (s.ltv, report.PCT), T("rate"): (rate, report.PCT),
        T("term"): (int(term), None), T("hold"): (int(hold), None), T("target"): (target, report.PCT),
        T("exit_mode"): (T("em_growth" if exit_mode == "growth" else "em_yield"), None),
        T("price_growth") if exit_mode == "growth" else T("exit_yield"):
            (price_growth if exit_mode == "growth" else exit_yield, report.PCT),
    }
    results = {
        T("gross"): (res.gross_yield, report.PCT), T("niy"): (res.net_initial_yield, report.PCT),
        T("uirr"): (res.unlevered_irr, report.PCT), T("lirr"): (res.levered_irr, report.PCT),
        T("em"): (res.equity_multiple, "0.00x"), T("npv", t=pct(target)): (res.npv, report.NTD),
        "Exit value": (res.exit_value, report.NTD), "Capital-gains tax": (res.exit_tax, report.NTD),
    }
    xlsx = report.build(addr.label, T(ASSETS[asset]), T(f"p_{pkey}"), inputs, results, cf, sens.map(
        lambda v: v if v is not None else None), comps_export, LIMITS[lang])
    st.download_button(T("download"), xlsx, file_name="taiwan_underwriting.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

with st.expander(T("limits")):
    for line_ in LIMITS[lang]:
        st.markdown(f"- {line_}")
