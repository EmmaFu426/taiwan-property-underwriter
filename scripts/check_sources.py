"""Check that the transaction-price open data can be downloaded and read.

    python scripts/check_sources.py
    python scripts/check_sources.py 新北市板橋區文化路一段100號
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from twunderwriter import address as A  # noqa: E402
from twunderwriter import comps as C  # noqa: E402
from twunderwriter import lvr  # noqa: E402

q = sys.argv[1] if len(sys.argv) > 1 else "臺北市大安區和平東路三段255巷12號5樓"
a = A.parse(q)
print(f"Address: {q}\n  → {a}\n")
ok = True
for kind, name, col in (("a", "Sales (買賣)", "ntd_ping"), ("c", "Leases (租賃)", "ntd_ping_month")):
    t0 = time.time()
    try:
        df, seasons = lvr.load(a.county, kind, 4)
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"✗ {name}: {e}\n")
        continue
    print(f"✓ {name}: {len(df):,} records, seasons {seasons} ({time.time() - t0:.0f}s)")
    rel = [x for x in seasons if x.isdigit()]
    print(f"  ten-day releases since the last quarter (前期): {rel or 'none'}")
    print("  latest release (本期) included" if "latest" in seasons else "  ✗ latest release (本期) not downloaded")
    print(f"  classes: {df['class'].value_counts().to_dict()}")
    if len(df):
        print(f"  dates: {df['date'].min().date()} → {df['date'].max().date()}")
    c = C.select(df, a, "highrise", col, 30)
    print(f"  comparables for a 30-ping tower flat: level={c.level}, n={c.n}, counts={c.counts}, "
          f"median={c.median():,.0f}" if c.n else f"  no comparables (counts {c.counts})")
    here = C.same_building(df, a)
    print(f"  records at this entrance: {len(here)}")
    if len(df):
        print("  sample row:", df.iloc[0][["district", "address", "type", "ping", col]].to_dict(), "\n")
    else:
        ok = False
        print("  ✗ no usable records after cleaning\n")
for kind, name, col in (("b", "Pre-sales (預售屋)", "ntd_ping"), ("land", "Land sales (土地)", "ntd_ping_land")):
    try:
        df, seasons = lvr.load(a.county, kind, 4)
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"✗ {name}: {e}\n")
        continue
    d = df[df["district"] == a.district]
    med = d[col].median() if len(d) else float("nan")
    extra = f", {d['project'].nunique()} projects" if kind == "b" else ""
    print(f"✓ {name}: {len(df):,} records; {a.district}: {len(d)}{extra}, median {med:,.0f} NT$/ping")
    if not len(df):
        ok = False
print("All sources OK" if ok else "Some sources failed")
