# Taiwan property underwriter · 台灣不動產投資試算

Screen a Taiwan property in five minutes: type an address, get comparable sale prices
and rents from the government's transaction records, and see what the deal returns
under Taiwan's mortgage caps and capital-gains tax.

輸入地址，自動帶入實價登錄的成交行情與租金，依央行信用管制與房地合一稅算出投資報酬。介面可切換中文／English。

**Author:** Kai-Ting (Emma) Fu · MSc Data Sciences & Business Analytics, ESSEC – CentraleSupélec ·
[LinkedIn](https://www.linkedin.com/in/kaitingfu)

**Live demo:** https://taiwan-property-underwriter-emmafu.streamlit.app

Companion project: [Paris residential underwriter](https://github.com/EmmaFu426/paris-property-underwriter)
(same model, French data and rules).

## What it does

| Step | What the tool does | Data |
|---|---|---|
| Find the property | Splits the address into city, district, road, lane, number and floor | — |
| The building | Year built, floors and building type from every record at the same entrance | 實價登錄 sales + leases |
| Market price | Median NT$/ping of comparable sales: same building → same lane (巷) → same road → same district (≥ 8 records, or pick the area), parking taken out, related-party deals removed | 實價登錄 sales (不動產買賣) |
| Market rent | Median NT$/ping/month of comparable leases, sub-let rooms removed | 實價登錄 leases (不動產租賃) |
| Returns | NOI, gross and net yield, DSCR, levered and unlevered IRR, equity multiple, NPV, **highest price that still meets your target IRR**, price × growth sensitivity | — |
| Taiwan rules | Central Bank loan caps by buyer (2nd home 70 %, 3rd+ / company / high-price homes 30 %), 房地合一稅 2.0 at exit (45 / 35 / 20 / 15 %) | rules.py, checked Dec 2026 |

Pick one of six purposes; each answers the few questions an investor asks first, in one sentence
and a handful of cards. The detailed records and professional metrics (IRR, NPV, DSCR, sensitivity)
are one click away.

| Purpose | You enter | The tool answers |
|---|---|---|
| **Buy to let** | price, down payment, rate, years held, rent, vacancy, refurbishment, taxes, management fee | cash needed · monthly cash flow · years to get the money back · profit at sale · how the price compares with nearby sales |
| **Buy to live in** | price, down payment, rate (or **新青安 3.0**), years you stay, rent of the same home | monthly payment and when it jumps · cost above renting · whether buying beats renting and investing the down payment |
| **Shop or office to let** | price, lettable area, rent per ping, vacancy, refurbishment, taxes, management fee, value growth | net income and yield · monthly cash flow · payback · **break-even rent per ping** · value added per NT$100 of extra rent |
| **Developer: land feasibility** | site area, asking land price, zoning (FAR, coverage), bonus floor area, product (homes, shops, offices, factories), sale price, construction cost, bank financing | **most you can pay for the land** (residual method) · saleable area and total sales · profit, margin and IRR at the asking price · break-even pre-sale price · peak equity · margin sensitivity, against nearby **pre-sale projects (預售屋)** and land sales |
| **Developer: urban renewal by joint development (都更協議合建)** | site area, zoning, bonus items (capped), owners' share, parking, flat and parking prices, construction cost, existing area and households | floor areas step by step (built, saleable, common-area ratio) · what owners receive per ping of land · developer's sales, itemised costs, profit and margins · own cash, return on it and break-even sales rate · own cash by project phase · each owner's flats, parking and value · sensitivity; checked against a working developer's sheet |
| **Redevelopment (都更／危老)** | old flat's price, land share and zoning (FAR, coverage, bonus) → area received, new flat's price per ping, years to completion | cash needed · value of the new flat · profit and annual return · **break-even price per ping of the new flat**, against recent new-building sales nearby |

新青安 is offered only to owner-occupiers (letting the home ends the subsidy), with its eligibility checks,
the loan split into a 新青安 part and a bank part, the stepped subsidised rate (1.775 % → 2.275 %),
interest-only years and the 10 % owner-occupier capital-gains rate after 6 years.

Four asset types: flats (walk-up, mid-rise, tower, studio), whole houses (透天厝), shops and offices.
Five investor profiles set the starting target return, holding period and loan; everything is editable.
Results download as an Excel file.

## Run it

```bash
pip install -r requirements.txt
streamlit run app.py
python scripts/check_sources.py      # checks the government download works
pytest -q                            # 61 tests
```

Turn on **Use offline sample data** to try the app without internet.

## Data

All data is free and official: the Ministry of the Interior's transaction-price open data
(https://plvr.land.moi.gov.tw/DownloadOpenData), downloaded per county and cached in `data/cache/`:
the quarterly files, plus every ten-day release published since the last quarter (前期) and the
latest one (本期), so records reach the same date as the government's search site (about five
years of Taipei sales and leases take ~70 MB). Since 實價登錄 2.0 the full street address is published, which lets the tool match
records to the same building.

## Method choices

- **Exit price** grows today's *market* value (comparable median × area), not the price paid,
  so overpaying is not recovered at exit. An exit-yield method is available too.
- **Areas** are title areas including common parts (權狀坪數), as Taiwan listings quote them.
- **Taxes**: capital-gains tax at exit is modelled; income tax on rent is not.

## Limits

See *How the inputs were pre-filled, and limits* in the app. In short: lease declarations are
not compulsory, holding taxes are rough estimates, land value increment tax is not modelled, and
the rules are as of December 2026.

## Layout

```
app.py                       Streamlit interface (中文 / English)
twunderwriter/
  address.py                 Taiwan address parsing, full-width digits, Chinese numerals
  lvr.py                     實價登錄 download and cleaning (sales, leases)
  comps.py                   comparable selection by building / road / district
  rules.py                   loan caps, 房地合一稅, cost defaults, with sources
  profiles.py                investor profiles
  engine.py                  cash flows, IRR, max price, sensitivity
  report.py                  Excel export
  i18n.py                    interface text
  sample.py                  synthetic records in the official CSV format
scripts/check_sources.py     live data check
tests/test_all.py
```

MIT licence.
