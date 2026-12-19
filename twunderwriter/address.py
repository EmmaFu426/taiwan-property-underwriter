"""Taiwan address handling: normalise and split a street address (門牌) so a
building can be matched against the transaction-price records (實價登錄).

The records write numbers in full-width digits and floors in Chinese numerals,
e.g. 臺北市大安區和平東路三段２５５巷１２號三樓, so both the user's address and
the records go through the same normalisation before they are compared.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# County / city → letter used in the open-data file names (a_lvr_land_a.csv = 臺北市 sales).
COUNTY_CODES = {
    "臺北市": "a", "臺中市": "b", "基隆市": "c", "臺南市": "d", "高雄市": "e", "新北市": "f",
    "宜蘭縣": "g", "桃園市": "h", "嘉義市": "i", "新竹縣": "j", "苗栗縣": "k", "南投縣": "m",
    "彰化縣": "n", "新竹市": "o", "雲林縣": "p", "嘉義縣": "q", "屏東縣": "t", "花蓮縣": "u",
    "臺東縣": "v", "金門縣": "w", "澎湖縣": "x", "連江縣": "z",
}
COUNTY_EN = {
    "臺北市": "Taipei City", "臺中市": "Taichung City", "基隆市": "Keelung City", "臺南市": "Tainan City",
    "高雄市": "Kaohsiung City", "新北市": "New Taipei City", "宜蘭縣": "Yilan County",
    "桃園市": "Taoyuan City", "嘉義市": "Chiayi City", "新竹縣": "Hsinchu County", "苗栗縣": "Miaoli County",
    "南投縣": "Nantou County", "彰化縣": "Changhua County", "新竹市": "Hsinchu City",
    "雲林縣": "Yunlin County", "嘉義縣": "Chiayi County", "屏東縣": "Pingtung County",
    "花蓮縣": "Hualien County", "臺東縣": "Taitung County", "金門縣": "Kinmen County",
    "澎湖縣": "Penghu County", "連江縣": "Lienchiang County",
}

# Districts of the two largest cities, to suggest the city when an address leaves it out.
TAIPEI = set("中正區 大同區 中山區 松山區 大安區 萬華區 信義區 士林區 北投區 內湖區 南港區 文山區".split())
NEW_TAIPEI = set(("板橋區 三重區 中和區 永和區 新莊區 新店區 樹林區 鶯歌區 三峽區 淡水區 汐止區 瑞芳區 土城區 "
                  "蘆洲區 五股區 泰山區 林口區 深坑區 石碇區 坪林區 三芝區 石門區 八里區 平溪區 雙溪區 貢寮區 "
                  "金山區 萬里區 烏來區").split())


def guess_county(district: str) -> str:
    """Most likely city for a district (大安區 is also in Taichung — the user can change it)."""
    if district in TAIPEI:
        return "臺北市"
    if district in NEW_TAIPEI:
        return "新北市"
    return ""


_FULLWIDTH = str.maketrans("０１２３４５６７８９－～，", "0123456789-~,")
_CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def normalise(s: str) -> str:
    """Full-width digits → ASCII, 台 → 臺, no spaces."""
    if not isinstance(s, str):
        return ""
    s = s.translate(_FULLWIDTH).replace("台", "臺").replace(" ", "").replace("　", "")
    return s


def cn_number(s: str) -> int | None:
    """二十三 → 23, 十二 → 12, 一百一十七 → 117, 一一七 → 117 (digit by digit), '12' → 12."""
    s = normalise(s)
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if not all(ch in _CN_DIGIT or ch in "十百千" for ch in s):
        return None
    if not any(ch in "十百千" for ch in s):                   # 一一七, 二五五
        return int("".join(str(_CN_DIGIT[ch]) for ch in s))
    if "千" in s:
        head, _, s = s.partition("千")
        return (cn_number(head) or 1) * 1000 + (cn_number(s.lstrip("零〇")) or 0)
    total, cur = 0, 0
    for ch in s:
        if ch == "百":
            total += (cur or 1) * 100
            cur = 0
        elif ch == "十":
            total += (cur or 1) * 10
            cur = 0
        else:
            cur = _CN_DIGIT[ch]
    return total + cur


def floor_number(s: str) -> int | None:
    """'三層' / '十二樓' / '地下一層' → 3 / 12 / -1. '全' or multi-floor → None."""
    s = normalise(s)
    if not s or "," in s or "，" in s or s.startswith("全"):
        return None
    if s.isdigit():
        return int(s)
    under = s.startswith("地下")
    s = s.replace("地下", "")
    m = re.match(r"([0-9零〇一二兩三四五六七八九十百]+)[層樓F]", s)
    if not m:
        return None
    n = cn_number(m.group(1))
    return -n if (n is not None and under) else n


_COUNTY = re.compile(r"^(.{2}[市縣])")
_DISTRICTS = (re.compile(r"^(.{1,3}?區)"), re.compile(r"^(.{1,3}?[鄉鎮市])"))
_ROAD = re.compile(r"^(.+?(?:路|街|大道|道))((?:[0-9一二三四五六七八九十]+)段)?")
_PARTS = {
    "lane": re.compile(r"([0-9]+)巷"),
    "alley": re.compile(r"([0-9]+)弄"),
    "number": re.compile(r"([0-9]+(?:之[0-9]+)?)號"),
}
_FLOOR = re.compile(r"號(.*)$")


@dataclass
class TwAddress:
    raw: str
    county: str = ""
    district: str = ""
    road: str = ""          # 和平東路三段 (road + section)
    lane: str = ""
    alley: str = ""
    number: str = ""        # 12 or 12之3
    floor: int | None = None
    unit_sub: str = ""      # 之7 in 二樓之7: several flats on one floor

    @property
    def county_code(self) -> str | None:
        return COUNTY_CODES.get(self.county)

    @property
    def building_key(self) -> str:
        """Same entrance = same building: road + lane + alley + number (no floor)."""
        if not (self.road and self.number):
            return ""
        return f"{self.road}|{self.lane}|{self.alley}|{self.number.split('之')[0]}"

    @property
    def unit_key(self) -> str:
        """One flat: building + floor + sub-number."""
        if not self.building_key or self.floor is None:
            return ""
        return f"{self.building_key}|{self.floor}|{self.unit_sub}"

    @property
    def lane_key(self) -> str:
        """Same lane (巷): in Taiwan a lane off a main road is often a different market from the road front."""
        return f"{self.road}|{self.lane}" if (self.road and self.lane) else ""

    @property
    def label(self) -> str:
        s = f"{self.county}{self.district}{self.road}"
        s += f"{self.lane}巷" if self.lane else ""
        s += f"{self.alley}弄" if self.alley else ""
        s += f"{self.number}號" if self.number else ""
        s += f"{self.floor}樓" if self.floor else ""
        s += f"之{self.unit_sub}" if self.unit_sub else ""
        return s


_CN_NUM = "零〇一二兩三四五六七八九十百千"


def canonical(raw: str) -> str:
    """Write an address one way, however it was typed: Chinese or full-width numerals before
    段/巷/弄/號/樓 become digits, 12-1號 and 12號之1 become 12之1號, B1 becomes 地下1樓."""
    s = normalise(raw).upper()
    s = re.sub(f"([{_CN_NUM}]+)(?=[段巷弄號樓層之])", lambda m: str(cn_number(m.group(1))), s)
    s = re.sub(f"之([{_CN_NUM}]+)", lambda m: f"之{cn_number(m.group(1))}", s)
    s = re.sub(r"([0-9]+)-([0-9]+)號", r"\1之\2號", s)
    s = re.sub(r"([0-9]+)號之([0-9]+)(?![0-9]*[樓層F])", r"\1之\2號", s)
    s = re.sub(r"號B([0-9]+)(?:F|樓)?", r"號地下\1樓", s)
    s = re.sub(r"號([0-9]+)F", r"號\1樓", s)
    return s


def parse(raw: str, county_hint: str = "", district_hint: str = "") -> TwAddress:
    """Split a Taiwan address. Records often omit the county, so hints can fill it in."""
    s = canonical(raw)
    a = TwAddress(raw=raw)
    m = _COUNTY.match(s)
    if m and m.group(1) in COUNTY_CODES:
        a.county, s = m.group(1), s[m.end():]
    else:
        a.county = normalise(county_hint)
    for rx in _DISTRICTS:
        m = rx.match(s)
        if m and not re.search(r"[路街道巷號]", m.group(1)):
            a.district, s = m.group(1), s[m.end():]
            break
    else:
        a.district = district_hint
    # A record may repeat the district or carry a village (里) and neighbourhood (鄰) before the road.
    s = re.sub(r"^.{1,4}里", "", s)
    s = re.sub(r"^[0-9]+鄰", "", s)
    m = _ROAD.match(s)
    if m:
        road, section = m.group(1), m.group(2) or ""
        if section:
            n = cn_number(section[:-1])
            section = f"{n}段" if n is not None else section
        a.road = road + section
        s = s[m.end():]
    for k, rx in _PARTS.items():
        mm = rx.search(s)
        if mm:
            setattr(a, k, mm.group(1))
    fm = _FLOOR.search(s)
    if fm:
        a.floor = floor_number(fm.group(1))
        sub = re.search(r"[樓層F]之([0-9]+)", fm.group(1))
        a.unit_sub = sub.group(1) if sub else ""
    return a


def road_key(road: str) -> str:
    """和平東路三段 → 和平東路 (for 'same road' comparables)."""
    return re.sub(r"[0-9]+段$", "", road)
