"""Transaction-price records (實價登錄) from the Ministry of the Interior.

Open data, published per quarter (season) and per county:
    https://plvr.land.moi.gov.tw/DownloadOpenData
    {county}_lvr_land_a.csv = sales of existing property (不動產買賣)
    {county}_lvr_land_b.csv = pre-sales of flats in projects under construction (預售屋買賣)
    {county}_lvr_land_c.csv = leases (不動產租賃)
The first row holds Chinese column names, the second their English names.
Dates are in the ROC calendar (1150315 = 2026-03-15). Areas are m².

Columns are found by name, not position, so a column added by the ministry
does not break the loader.
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import date

import numpy as np
import pandas as pd

from . import address as addr
from .http import CACHE_DIR, HEADERS, SourceError, get_file

BASE = "https://plvr.land.moi.gov.tw/DownloadSeason"
CURRENT = "https://plvr.land.moi.gov.tw/Download"     # 本期: the latest ten-day release
HISTORY = "https://plvr.land.moi.gov.tw/DownloadHistory"   # 前期: earlier ten-day releases since the last quarter
HISTORY_LIST = "https://plvr.land.moi.gov.tw/DownloadHistory_ajax_list"
PING = 3.30579                                   # m² per 坪 (ping)

# Column name fragments → our field names. First match wins.
SALE_COLS = {
    "district": ["鄉鎮市區"], "target": ["交易標的"], "address": ["土地位置建物門牌"],
    "date": ["交易年月日"], "floor": ["移轉層次"], "floors_total": ["總樓層數"],
    "type": ["建物型態"], "use": ["主要用途"], "built": ["建築完成年月"],
    "area_m2": ["建物移轉總面積"], "rooms": ["建物現況格局-房"], "living": ["建物現況格局-廳"],
    "baths": ["建物現況格局-衛"], "mgmt": ["有無管理組織"], "price": ["總價元"],
    "unit_m2": ["單價元平方公尺"], "park_type": ["車位類別"], "park_area": ["車位移轉總面積"],
    "park_price": ["車位總價元"], "note": ["備註"], "id": ["編號"], "main_area": ["主建物面積"],
    "elevator": ["電梯"], "land_m2": ["土地移轉總面積"], "zone": ["都市土地使用分區"],
    "project": ["建案名稱"], "cancel": ["解約情形"], "deal_units": ["交易筆棟數"],
}
RENT_COLS = {
    "district": ["鄉鎮市區"], "target": ["交易標的"], "address": ["土地位置建物門牌"],
    "date": ["租賃年月日"], "floor": ["租賃層次"], "floors_total": ["總樓層數"],
    "type": ["建物型態"], "use": ["主要用途"], "built": ["建築完成年月"],
    "area_m2": ["建物總面積"], "rooms": ["建物現況格局-房"], "living": ["建物現況格局-廳"],
    "baths": ["建物現況格局-衛"], "furnished": ["有無附傢俱"], "rent": ["總額元"],
    "unit_m2": ["單價元平方公尺"], "park_type": ["車位類別"], "park_rent": ["車位總額元"],
    "note": ["備註"], "id": ["編號"], "lease_type": ["出租型態"], "elevator": ["電梯"],
}

# Remarks that mark a price as not at arm's length or not the whole property: related parties,
# distressed or public sales, partial shares, split land/building registration (often pre-sale
# handovers priced in parts), redevelopment premiums.
SPECIAL = re.compile(
    "親友|員工|共有人|特殊關係|親屬|關係人|急買|急賣|債權債務|瑕疵|凶宅|毛胚|持分|權利範圍|"
    "政府機關|法拍|標售|標讓|未辦繼承|地上權|分件登記|重建|都更|重劃"
)
# Not excluded on purpose: 增建, 陽臺外推, 頂樓加蓋, 夾層 — common in Taiwan, about a third of sales.

# 建物型態 → asset class used by the tool. Sales files since 2025 only use five building types
# (公寓, 華廈, 住宅大樓, 透天厝, 其他), so shops and offices are found from the main use
# (主要用途) and the floor: commercial use on the ground floor = shop.
def asset_class(building_type: str, use: str = "", floor_text: str = "") -> str:
    t, u, f = str(building_type), str(use), addr.normalise(str(floor_text))
    if "店面" in t or "店鋪" in t:
        return "shop"
    if "辦公" in t:
        return "office"
    if "辦公" in u or "事務所" in u or "商辦" in u:
        return "office"
    if ("商業" in u or "零售" in u) and (f.startswith("一層") or f.startswith("1層")):
        return "shop"
    if "工廠" in t or "廠辦" in t or "倉庫" in t or "工業" in u or "廠房" in u:
        return "factory"
    if "透天" in t:
        return "house"
    if "套房" in t:
        return "studio"
    if "公寓" in t:
        return "walkup"
    if "華廈" in t:
        return "midrise"
    if "大樓" in t:
        return "highrise"
    return "other"


RESIDENTIAL = {"studio", "walkup", "midrise", "highrise"}


def season_code(y_roc: int, q: int) -> str:
    return f"{y_roc}S{q}"


def recent_seasons(n: int, today: date | None = None) -> list[str]:
    """Candidate seasons, newest first, starting with the quarter before the current one."""
    today = today or date.today()
    y, q = today.year - 1911, (today.month - 1) // 3 + 1
    out = []
    for _ in range(n + 4):          # a few extra: the newest season may not be published yet
        q -= 1
        if q == 0:
            y, q = y - 1, 4
        out.append(season_code(y, q))
    return out


def _is_lvr_csv(data: bytes) -> bool:
    head = data[:400].decode("utf-8-sig", errors="ignore")
    return "鄉鎮市區" in head


def fetch_csv(county_code: str, kind: str, season: str) -> bytes | None:
    """One county × kind × season. Tries the single file, then the season zip.
    Returns None when the season is not published (the site answers 200 with an HTML page)."""
    name = f"{county_code}_lvr_land_{kind}.csv"
    path = get_file(f"{BASE}?season={season}&fileName={name}", ".csv", max_age_days=3650, timeout=90)
    if path is not None:
        data = path.read_bytes()
        if _is_lvr_csv(data):
            return data
        path.unlink(missing_ok=True)            # an HTML message page, not data
    zpath = get_file(f"{BASE}?season={season}&type=zip&fileName=lvr_landcsv.zip", ".zip",
                     max_age_days=3650, timeout=180)
    if zpath is None:
        return None
    try:
        with zipfile.ZipFile(zpath) as z:
            member = next((m for m in z.namelist() if m.lower().endswith(name)), None)
            return z.read(member) if member else None
    except zipfile.BadZipFile:
        zpath.unlink(missing_ok=True)
        return None


def fetch_current(county_code: str, kind: str) -> bytes | None:
    """The latest release (本期), published every ten days and not yet in a quarterly file.
    The government website shows these records too. Refreshed daily."""
    name = f"{county_code}_lvr_land_{kind}.csv"
    path = get_file(f"{CURRENT}?fileName={name}", ".csv", max_age_days=1, timeout=90)
    if path is not None:
        data = path.read_bytes()
        if _is_lvr_csv(data):
            return data
        path.unlink(missing_ok=True)
    zpath = get_file(f"{CURRENT}?type=zip&fileName=lvr_landcsv.zip", ".zip", max_age_days=1, timeout=180)
    if zpath is None:
        return None
    try:
        with zipfile.ZipFile(zpath) as z:
            member = next((m for m in z.namelist() if m.lower().endswith(name)), None)
            return z.read(member) if member else None
    except zipfile.BadZipFile:
        zpath.unlink(missing_ok=True)
        return None


def release_dates() -> list[str]:
    """Ten-day releases published since the last quarterly file (前期下載), e.g. ['20261001', …].
    Read from the download page's list; refreshed daily."""
    path = get_file(HISTORY_LIST, ".html", max_age_days=1, timeout=30)
    if path is None:
        return []
    html = path.read_text(encoding="utf-8", errors="ignore")
    return sorted(set(re.findall(r"downloadLast\('(\d{8})'\)", html)))


def fetch_release(date_str: str, county_code: str, kind: str) -> bytes | None:
    """One county's file from a past ten-day release. Each release is a nationwide zip
    (~15 MB); its sales and lease files for every county are kept, the zip is not."""
    import requests

    name = f"{county_code}_lvr_land_{kind}.csv"
    folder = CACHE_DIR / f"release_{date_str}"
    target = folder / name
    if target.exists():
        return target.read_bytes()
    if (folder / "_done_abc").exists():
        return None                                # release has no file for this county
    try:
        r = requests.get(f"{HISTORY}?type=history&fileName={date_str}", headers=HEADERS, timeout=180)
        r.raise_for_status()
        z = zipfile.ZipFile(io.BytesIO(r.content))
    except (requests.RequestException, zipfile.BadZipFile) as e:
        raise SourceError(f"release {date_str} → {e}") from e
    folder.mkdir(parents=True, exist_ok=True)
    for m in z.namelist():
        base = m.lower().rsplit("/", 1)[-1]
        if re.fullmatch(r"[a-z]_lvr_land_[abc]\.csv", base):
            (folder / base).write_bytes(z.read(m))
    (folder / "_done_abc").write_text("ok")
    return target.read_bytes() if target.exists() else None


def read_csv(data: bytes) -> pd.DataFrame:
    try:
        df = pd.read_csv(io.BytesIO(data), encoding="utf-8-sig", dtype=str, keep_default_na=False)
    except pd.errors.ParserError:
        # A few rows carry an unquoted comma in a late text field, e.g. 棟及號 "A3-1,2F號" in
        # pre-sale files. Fold the surplus into the field before the last one.
        n = len(pd.read_csv(io.BytesIO(data), encoding="utf-8-sig", nrows=0).columns)
        fix = lambda bad: bad[: n - 2] + [",".join(bad[n - 2: len(bad) - 1]), bad[-1]]  # noqa: E731
        df = pd.read_csv(io.BytesIO(data), encoding="utf-8-sig", dtype=str, keep_default_na=False,
                         engine="python", on_bad_lines=fix)
    # Second row repeats the header in English.
    if len(df) and str(df.iloc[0, 0]).lower().startswith("the villages"):
        df = df.iloc[1:]
    elif len(df) and re.match(r"^[A-Za-z ]+$", str(df.iloc[0, 0])):
        df = df.iloc[1:]
    return df.reset_index(drop=True)


def resolve(columns: list[str], wanted: dict[str, list[str]]) -> dict[str, str]:
    """Exact name first, then a name that starts with the fragment, then one that contains it
    (so 總價元 does not pick 車位總價元, nor 編號 pick 移轉編號)."""
    out = {}
    for key, frags in wanted.items():
        for frag in frags:
            hit = (next((c for c in columns if c == frag), None)
                   or next((c for c in columns if c.startswith(frag)), None)
                   or next((c for c in columns if frag in c), None))
            if hit:
                out[key] = hit
                break
    return out


def roc_date(s) -> pd.Timestamp:
    s = addr.normalise(str(s)).strip()
    m = re.match(r"^(\d{2,3})(\d{2})(\d{2})$", s)
    if not m:
        return pd.NaT
    try:
        return pd.Timestamp(int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3)))
    except ValueError:
        return pd.NaT


def roc_year(s) -> float:
    s = addr.normalise(str(s)).strip()
    m = re.match(r"^(\d{2,3})\d{4}$", s)
    return float(int(m.group(1)) + 1911) if m else np.nan


def _num(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series.map(lambda v: addr.normalise(str(v)).replace(",", "")), errors="coerce")


def _common(raw: pd.DataFrame, cols: dict[str, str], county: str) -> pd.DataFrame:
    g = lambda k: raw[cols[k]] if k in cols else pd.Series([""] * len(raw), index=raw.index)  # noqa: E731
    df = pd.DataFrame(index=raw.index)
    df["district"] = g("district").map(addr.normalise)
    df["address"] = g("address").map(addr.normalise)
    parsed = [addr.parse(a, county, d) for a, d in zip(df["address"], df["district"])]
    df["road"] = [p.road for p in parsed]
    df["building_key"] = [p.building_key for p in parsed]
    df["lane_key"] = [p.lane_key for p in parsed]
    df["unit_key"] = [p.unit_key for p in parsed]
    df["type"] = g("type")
    df["class"] = [asset_class(t, u, f) for t, u, f in zip(g("type"), g("use"), g("floor"))]
    df["use"] = g("use")
    df["target"] = g("target")
    df["floor"] = g("floor").map(addr.floor_number)
    df["floors_total"] = g("floors_total").map(addr.floor_number)
    df["year_built"] = g("built").map(roc_year)
    df["area_m2"] = _num(g("area_m2"))
    df["rooms"] = _num(g("rooms"))
    df["note"] = g("note")
    df["special"] = df["note"].str.contains(SPECIAL, na=False)
    df["id"] = g("id")
    return df


def to_sales(raw: pd.DataFrame, county: str) -> pd.DataFrame:
    """Clean sales: buildings only, parking taken out of price and area, NT$ per ping."""
    cols = resolve(list(raw.columns), SALE_COLS)
    df = _common(raw, cols, county)
    df["date"] = raw[cols["date"]].map(roc_date) if "date" in cols else pd.NaT
    df["price"] = _num(raw[cols["price"]])
    park_p = _num(raw[cols["park_price"]]).fillna(0) if "park_price" in cols else 0
    park_a = _num(raw[cols["park_area"]]).fillna(0) if "park_area" in cols else 0
    has_park = raw[cols["park_type"]].astype(str).str.strip().ne("") if "park_type" in cols else False
    df["parking"] = has_park
    n_park = (raw[cols["deal_units"]].astype(str).str.extract(r"車位(\d+)")[0].astype(float)
              if "deal_units" in cols else pd.Series(np.nan, index=raw.index))
    df["n_park"] = n_park.fillna(0)
    df["park_price_each"] = np.where(df["n_park"] > 0, park_p / df["n_park"].where(df["n_park"] > 0, 1), np.nan)
    df["parking_unpriced"] = has_park & (park_p == 0)
    df["price_ex_park"] = df["price"] - park_p
    df["area_ex_park_m2"] = df["area_m2"] - park_a
    df["ping"] = df["area_ex_park_m2"] / PING
    df["ntd_ping"] = df["price_ex_park"] / df["ping"]
    df["land_ping"] = (_num(raw[cols["land_m2"]]) / PING) if "land_m2" in cols else np.nan   # land share (持分)
    df = df[df["target"].str.contains("建物", na=False)]          # 房地 or 建物; drops land-only and parking-only
    df = df[(df["ping"] > 2) & (df["price_ex_park"] > 0)]
    df = df.drop_duplicates("id") if df["id"].ne("").any() else df
    return df.reset_index(drop=True)


def to_presales(raw: pd.DataFrame, county: str) -> pd.DataFrame:
    """Clean pre-sales (預售屋): like sales, plus the project name; cancelled contracts removed."""
    cols = resolve(list(raw.columns), SALE_COLS)
    if "cancel" in cols:
        raw = raw[raw[cols["cancel"]].astype(str).str.strip().eq("")]
    df = to_sales(raw, county) if len(raw) else to_sales(raw.iloc[0:0], county)
    proj = raw[cols["project"]].map(addr.normalise) if "project" in cols else pd.Series("", index=raw.index)
    ids = raw[cols["id"]] if "id" in cols else None
    if ids is not None and len(df):
        df["project"] = df["id"].map(dict(zip(ids, proj))).fillna("")
    else:
        df["project"] = ""
    return df


LAND_EXCLUDE = re.compile("道路|公共設施|保留地|農|保護|河川|墓|機關|學校|公園")


def to_land(raw: pd.DataFrame, county: str) -> pd.DataFrame:
    """Land-only sales (交易標的 = 土地) in urban zones, NT$ per 坪 of land.
    Land is recorded by parcel number (地號), not street, so it is compared by district and zone."""
    cols = resolve(list(raw.columns), SALE_COLS)
    if "target" not in cols or "land_m2" not in cols:
        return pd.DataFrame(columns=["district", "zone", "date", "land_ping", "price", "ntd_ping_land", "note"])
    raw = raw[raw[cols["target"]].astype(str).str.strip().eq("土地")]
    g = lambda k: raw[cols[k]] if k in cols else pd.Series([""] * len(raw), index=raw.index)  # noqa: E731
    df = pd.DataFrame({
        "district": g("district").map(addr.normalise), "address": g("address").map(addr.normalise),
        "zone": g("zone").astype(str), "date": g("date").map(roc_date), "price": _num(g("price")),
        "land_m2": _num(g("land_m2")), "note": g("note").astype(str), "id": g("id"),
    })
    df["land_ping"] = df["land_m2"] / PING
    df["ntd_ping_land"] = df["price"] / df["land_ping"]
    df["zone_class"] = np.where(df["zone"].str.startswith("商"), "商", np.where(df["zone"].str.startswith("住"), "住", "其他"))
    df = df[~df["zone"].str.contains(LAND_EXCLUDE) & ~df["note"].str.contains(SPECIAL) & ~df["note"].str.contains(LAND_EXCLUDE)]
    df = df[(df["land_ping"] >= 10) & (df["price"] > 0)]
    return df.reset_index(drop=True)


def to_rents(raw: pd.DataFrame, county: str) -> pd.DataFrame:
    """Clean leases: monthly rent, NT$ per ping per month."""
    cols = resolve(list(raw.columns), RENT_COLS)
    df = _common(raw, cols, county)
    df["date"] = raw[cols["date"]].map(roc_date) if "date" in cols else pd.NaT
    df["rent"] = _num(raw[cols["rent"]])
    park_r = _num(raw[cols["park_rent"]]).fillna(0) if "park_rent" in cols else 0
    df["rent_ex_park"] = df["rent"] - park_r
    df["ping"] = df["area_m2"] / PING
    df["ntd_ping_month"] = df["rent_ex_park"] / df["ping"]
    df["furnished"] = raw[cols["furnished"]].astype(str).str.contains("有") if "furnished" in cols else False
    df["lease_type"] = raw[cols["lease_type"]] if "lease_type" in cols else ""
    df = df[df["target"].str.contains("建物|房屋", na=False)]          # 租賃房屋 (+車位); drops land and parking
    # Rooms sub-let inside a flat are priced per bed, not per flat.
    df = df[~df["lease_type"].astype(str).str.contains("分租")]
    df = df[(df["ping"] > 2) & (df["rent_ex_park"] > 0)]
    return _dedupe_leases(df)


def _dedupe_leases(df: pd.DataFrame) -> pd.DataFrame:
    """A renewal of the same flat is filed again; keep the latest lease per flat."""
    if df.empty:
        return df.reset_index(drop=True)
    key = df["address"] + "|" + df["ping"].round(1).astype(str)
    return df.assign(_k=key).sort_values("date").drop_duplicates("_k", keep="last").drop(columns="_k") \
        .reset_index(drop=True)


CLEANERS = {"a": to_sales, "b": to_presales, "c": to_rents, "land": to_land}
FILE_OF = {"a": "a", "b": "b", "c": "c", "land": "a"}


def load(county_name: str, kind: str, n_seasons: int) -> tuple[pd.DataFrame, list[str]]:
    """Download and clean the last n published seasons for one county.
    kind: 'a' sales, 'b' pre-sales, 'c' leases, 'land' land-only sales (from the sales file)."""
    clean = CLEANERS[kind]
    kind_file = FILE_OF[kind]
    code = addr.COUNTY_CODES.get(county_name)
    if not code:
        raise SourceError(f"Unknown county: {county_name}")
    frames, got = [], []
    for season in recent_seasons(n_seasons):
        if len(got) == n_seasons:
            break
        try:
            data = fetch_csv(code, kind_file, season)
        except SourceError:
            data = None
        if data is None:
            continue
        frames.append(clean(read_csv(data), county_name))
        got.append(season)
    # Records published after the last quarterly file: earlier ten-day releases, then the latest one.
    try:
        releases = release_dates()
    except SourceError:
        releases = []
    for d in releases:
        try:
            data = fetch_release(d, code, kind_file)
        except SourceError:
            continue
        if data is not None:
            frames.insert(0, clean(read_csv(data), county_name))
            got.insert(0, d)
    try:
        cur = fetch_current(code, kind_file)
    except SourceError:
        cur = None
    if cur is not None:
        frames.insert(0, clean(read_csv(cur), county_name))
        got.insert(0, "latest")
    if not frames:
        raise SourceError("No transaction-price file could be downloaded (plvr.land.moi.gov.tw).")
    df = pd.concat(frames, ignore_index=True)
    # The same deal can be reported again in a later season.
    if "id" in df and df["id"].ne("").any():
        df = df.drop_duplicates("id")
    if kind == "c":
        df = _dedupe_leases(df)
    return df.reset_index(drop=True), got
