"""Synthetic records in the exact shape of the open-data CSV files, for demos without
internet and for tests. Numbers are invented but sized like Taipei's 2026 market:
flats ~NT$800k–1m per ping in 大安區, rents ~NT$1,500–1,800 per ping a month."""
from __future__ import annotations

import io

import numpy as np
import pandas as pd

SAMPLE_ADDRESS = "臺北市大安區和平東路三段255巷12號5樓"
COUNTY = "臺北市"

SALE_HEADER = [
    "鄉鎮市區", "交易標的", "土地位置建物門牌", "土地移轉總面積平方公尺", "都市土地使用分區",
    "非都市土地使用分區", "非都市土地使用編定", "交易年月日", "交易筆棟數", "移轉層次", "總樓層數",
    "建物型態", "主要用途", "主要建材", "建築完成年月", "建物移轉總面積平方公尺", "建物現況格局-房",
    "建物現況格局-廳", "建物現況格局-衛", "建物現況格局-隔間", "有無管理組織", "總價元", "單價元平方公尺",
    "車位類別", "車位移轉總面積(平方公尺)", "車位總價元", "備註", "編號", "主建物面積", "附屬建物面積",
    "陽台面積", "電梯", "移轉編號",
]
RENT_HEADER = [
    "鄉鎮市區", "交易標的", "土地位置建物門牌", "土地面積平方公尺", "都市土地使用分區", "非都市土地使用分區",
    "非都市土地使用編定", "租賃年月日", "租賃筆棟數", "租賃層次", "總樓層數", "建物型態", "主要用途",
    "主要建材", "建築完成年月", "建物總面積平方公尺", "建物現況格局-房", "建物現況格局-廳",
    "建物現況格局-衛", "建物現況格局-隔間", "有無管理組織", "有無附傢俱", "總額元", "單價元平方公尺",
    "車位類別", "車位面積平方公尺", "車位總額元", "備註", "編號", "出租型態", "有無管理員", "租賃期間",
    "有無電梯", "附屬設備", "租賃住宅服務",
]
PING = 3.30579
FW = str.maketrans("0123456789", "０１２３４５６７８９")
CN = "零一二三四五六七八九"

# district, road, lanes/numbers, type, use, NT$/ping sale, NT$/ping/month rent, floors, built (ROC)
SPOTS = [
    ("大安區", "和平東路三段", "255巷12號", "住宅大樓(11層含以上有電梯)", "住家用", 950_000, 1_650, 12, 98),
    ("大安區", "和平東路三段", "1號", "華廈(10層含以下有電梯)", "住家用", 880_000, 1_550, 8, 85),
    ("大安區", "復興南路一段", "100號", "住宅大樓(11層含以上有電梯)", "住家用", 1_050_000, 1_750, 15, 102),
    ("大安區", "和平東路三段", "60巷3號", "公寓(5樓含以下無電梯)", "住家用", 680_000, 1_300, 5, 68),
    ("大安區", "和平東路三段", "20號", "店面(店鋪)", "商業用", 1_500_000, 4_000, 1, 80),
    ("大安區", "復興南路一段", "200號", "辦公商業大樓", "辦公用", 720_000, 1_700, 14, 90),
    ("文山區", "興隆路二段", "50巷8號", "透天厝", "住家用", 560_000, 900, 4, 75),
    ("中山區", "南京東路二段", "88號", "住宅大樓(11層含以上有電梯)", "住家用", 800_000, 1_500, 14, 100),
]


def _cn_floor(n: int) -> str:
    if n < 10:
        return CN[n] + "層"
    if n < 20:
        return "十" + (CN[n - 10] if n > 10 else "") + "層"
    return CN[n // 10] + "十" + (CN[n % 10] if n % 10 else "") + "層"


def _roc_date(rng, start_roc=113, end_roc=115) -> str:
    y = int(rng.integers(start_roc, end_roc + 1))
    m = int(rng.integers(1, 10 if y == end_roc else 13))
    return f"{y}{m:02d}{int(rng.integers(1, 29)):02d}"


def _csv(header, rows) -> bytes:
    en = ["The villages and towns urban district"] + [f"col{i}" for i in range(1, len(header))]
    df = pd.DataFrame([en] + rows, columns=header)
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    return buf.getvalue().encode("utf-8-sig")


def sales_csv(seed: int = 7) -> bytes:
    rng = np.random.default_rng(seed)
    rows, k = [], 0
    for dist, road, num, typ, use, ppp, _, floors, built in SPOTS:
        n = 30 if "255巷" in num else 14
        for _ in range(n):
            k += 1
            house = "透天" in typ
            ping = float(rng.uniform(25, 45)) if house else float(rng.choice([12, 22, 30, 38, 48]) * rng.uniform(0.9, 1.1))
            unit = ppp * float(rng.normal(1, 0.08))
            park = (not house) and rng.random() < 0.4 and "店面" not in typ
            park_price = int(rng.uniform(2.2e6, 3.2e6)) if park else 0
            park_m2 = 33.0 if park else 0.0
            price = int(unit * ping + park_price)
            area = ping * PING + park_m2
            floor = 1 if "店面" in typ else int(rng.integers(2, floors + 1))
            n2 = num.split("號")[0]
            addr = f"臺北市{dist}{road}{n2}號{CN[floor] if floor < 10 else _cn_floor(floor)[:-1]}樓".translate(FW)
            note = "親友、員工、共有人或其他特殊關係間之交易。" if rng.random() < 0.05 else ""
            rows.append([
                dist, "房地(土地+建物)+車位" if park else "房地(土地+建物)", addr,
                f"{ping * PING * (0.4 if '公寓' in typ else 0.8 if house else 0.15):.2f}", "住",
                "", "", _roc_date(rng), "土地1建物1車位1" if park else "土地1建物1車位0",
                "全" if house else _cn_floor(floor), _cn_floor(floors), typ, use, "鋼筋混凝土造", f"{built:03d}0601",
                f"{area:.2f}", str(int(rng.integers(1, 4))), "2", "1", "有", "有" if not house else "無",
                str(price), f"{price / area:.0f}", "坡道平面" if park else "", f"{park_m2:.2f}", str(park_price),
                note, f"RPSAMPLE{k:05d}", f"{ping * 0.65 * PING:.2f}", "0", f"{ping * 0.05 * PING:.2f}",
                "無" if "公寓" in typ or house else "有", "",
            ])
    rows += land_rows(rng)
    return _csv(SALE_HEADER, rows)


def rents_csv(seed: int = 11) -> bytes:
    rng = np.random.default_rng(seed)
    rows, k = [], 0
    for dist, road, num, typ, use, _, rpp, floors, built in SPOTS:
        for _ in range(16):
            k += 1
            house = "透天" in typ
            ping = float(rng.uniform(25, 45)) if house else float(rng.choice([10, 20, 28, 36]) * rng.uniform(0.9, 1.1))
            rent = int(rpp * float(rng.normal(1, 0.1)) * ping / 100) * 100
            area = ping * PING
            floor = 1 if "店面" in typ else int(rng.integers(2, floors + 1))
            n2 = num.split("號")[0]
            addr = f"臺北市{dist}{road}{n2}號{CN[floor] if floor < 10 else _cn_floor(floor)[:-1]}樓".translate(FW)
            rows.append([
                dist, "租賃房屋", addr, "", "住", "", "", _roc_date(rng), "土地0建物1車位0", _cn_floor(floor),
                str(floors), typ, use, "鋼筋混凝土造", f"{built:03d}0601", f"{area:.2f}",
                str(int(rng.integers(1, 4))), "1", "1", "有", "有", "有" if rng.random() < 0.6 else "無",
                str(rent), f"{rent / area:.0f}", "", "0", "0", "", f"RRSAMPLE{k:05d}", "整棟(戶)出租",
                "有", "1130101~1140101", "有", "冷氣", "",
            ])
    return _csv(RENT_HEADER, rows)


PRESALE_HEADER = [c for c in SALE_HEADER if c not in ("主建物面積", "附屬建物面積", "陽台面積", "電梯", "移轉編號")] + [
    "建案名稱", "棟及號", "解約情形"]
# project, district, road + number, NT$/ping
PROJECTS = [
    ("和平新苑", "大安區", "和平東路三段300號", 1_250_000),
    ("復興之星", "大安區", "復興南路一段250號", 1_350_000),
    ("興隆綠境", "文山區", "興隆路二段100號", 780_000),
]


def presales_csv(seed: int = 13) -> bytes:
    rng = np.random.default_rng(seed)
    rows, k = [], 0
    for name, dist, road, ppp in PROJECTS:
        for _ in range(12):
            k += 1
            ping = float(rng.choice([20, 28, 35, 45]) * rng.uniform(0.95, 1.05))
            park = rng.random() < 0.5
            park_price = int(rng.uniform(2.5e6, 3.5e6)) if park else 0
            price = int(ppp * float(rng.normal(1, 0.05)) * ping + park_price)
            area = ping * PING + (35.0 if park else 0.0)
            floor = int(rng.integers(3, 25))
            cancelled = "1150901全部解約" if rng.random() < 0.05 else ""
            rows.append([
                dist, "房地(土地+建物)+車位" if park else "房地(土地+建物)", f"臺北市{dist}{road}", "5.0", "住", "", "",
                _roc_date(rng, 114, 115), "土地1建物1車位1" if park else "土地1建物1車位0", _cn_floor(floor), "二十五層",
                "住宅大樓(11層含以上有電梯)", "住家用", "鋼筋混凝土造", "", f"{area:.2f}", "3", "2", "2", "有", "有",
                str(price), f"{price / area:.0f}", "坡道平面" if park else "", "35.0" if park else "0.0", str(park_price),
                "", f"RBSAMPLE{k:05d}", name, f"A棟{floor}F", cancelled,
            ])
    return _csv(PRESALE_HEADER, rows)


def land_rows(rng) -> list[list]:
    """Land-only sales (土地) added to the sales file."""
    rows = []
    for k, (dist, zone, ppp) in enumerate([("大安區", "住", 3_200_000)] * 10 + [("大安區", "商", 5_000_000)] * 6
                                         + [("文山區", "住", 1_300_000)] * 8):
        m2 = float(rng.uniform(40, 400))
        price = int(ppp * float(rng.normal(1, 0.12)) * m2 / PING)
        rows.append([
            dist, "土地", f"{dist[:2]}段{k + 1}地號", f"{m2:.2f}", zone, "", "", _roc_date(rng), "土地1建物0車位0", "", "",
            "其他", "", "", "", "0.0", "0", "0", "0", "無", "無", str(price), f"{price / m2:.0f}", "", "0.0", "0", "",
            f"RLSAMPLE{k:05d}", "0.0", "0.0", "0.0", "無", "",
        ])
    return rows
