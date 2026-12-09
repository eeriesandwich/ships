"""Download Global Fishing Watch AIS vessel presence grids around the seven choke points.

Run on your own computer, from the project folder, with GFW_TOKEN set:

    py prep/11_download_gfw_presence.py            # everything (cached months are skipped)
    py prep/11_download_gfw_presence.py --test     # latest month per choke point only

One request per choke point and month, 0.1 degree cells, June 2023 to
November 2026. Each monthly zip is cached under data/raw/gfw/ (git-ignored).

Output: data/out/vessel_presence.csv
    chokepoint, month, lat, lon, hours, vessels, baseline_vessels,
    pct_vs_baseline, water_cell

hours      vessel presence hours in the cell that month
vessels    distinct ships seen in the cell that month. A ship crossing several
           cells is counted in each, so cells must not be added up as "ships".
baseline_vessels  mean of vessels over the choke point's baseline months
           (see BASELINE in gfw_common.py), with absent months as zero
pct_vs_baseline   100 * (vessels / baseline_vessels - 1)
water_cell 1 if the cell had ships in at least half of the baseline months.
           Cells that light up only later are mostly on land, from GPS
           jamming and spoofing during the 2026 Gulf war, and are dropped
           from the Tableau export.

Licence and attribution: see gfw_common.py.
AIS caveat: ships with transponders off are missing, so conflict zones are undercounted.
"""
import argparse
import time

import pandas as pd

from gfw_common import (BASELINE, OUT, RAW, REGIONS, add_months, months,
                        read_zip, report, token)


def fetch_month(tok, cp, bbox, month):
    cache = RAW / f"presence_{cp}_{month}.zip"
    if cache.exists():
        return cache.read_bytes()
    print(f"  fetching {cp} {month}")
    blob = report(tok, bbox, {
        "spatial-resolution": "LOW",
        "temporal-resolution": "MONTHLY",
        "group-by": "FLAG",
        "datasets[0]": "public-global-presence:latest",
        "date-range": f"{month}-01,{add_months(month, 1)}-01",
        "format": "CSV",
        "spatial-aggregation": "false",
    })
    cache.write_bytes(blob)
    time.sleep(1)
    return blob


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true")
    args = ap.parse_args()
    tok = token()
    RAW.mkdir(parents=True, exist_ok=True)

    # earlier runs used the name red_sea for the Bab el-Mandeb box
    for old in RAW.glob("presence_red_sea_*.zip"):
        old.rename(RAW / old.name.replace("red_sea", "bab_el_mandeb"))

    frames = []
    for cp, bbox in REGIONS.items():
        todo = months()[-1:] if args.test else months()
        print(f"{cp}: {len(todo)} months")
        for month in todo:
            df = read_zip(fetch_month(tok, cp, bbox, month))
            if "time_range" in df.columns:
                df = df[df["time_range"].astype(str).str.startswith(month)]
            g = df.groupby(["lat", "lon"], as_index=False)[["hours", "vessels"]].sum()
            g.insert(0, "month", month)
            g.insert(0, "chokepoint", cp)
            frames.append(g)
        last = frames[-1]
        print(f"    {month}: {len(last)} cells, busiest cell {last['vessels'].max():,.0f} ships")

    if args.test:
        print("\nTest run done.")
        return

    d = pd.concat(frames, ignore_index=True)
    parts = []
    for cp, (b0, b1) in BASELINE.items():
        x = d[d.chokepoint == cp]
        base_months = [m for m in months() if b0 <= m <= b1]
        b = x[x.month.isin(base_months)]
        stats = b.groupby(["lat", "lon"]).agg(baseline_sum=("vessels", "sum"),
                                              months_present=("vessels", "size")).reset_index()
        stats["baseline_vessels"] = stats.baseline_sum / len(base_months)
        stats["water_cell"] = (stats.months_present >= len(base_months) / 2).astype(int)
        x = x.merge(stats[["lat", "lon", "baseline_vessels", "water_cell"]],
                    on=["lat", "lon"], how="left")
        x["water_cell"] = x["water_cell"].fillna(0).astype(int)
        x["baseline_vessels"] = x["baseline_vessels"].round(2)
        x["pct_vs_baseline"] = (100 * (x.vessels / x.baseline_vessels - 1)).where(
            x.baseline_vessels > 0).round(1)
        parts.append(x)
        dropped = x[x.water_cell == 0]
        print(f"{cp:18s} baseline {b0}..{b1}: {int(stats.water_cell.sum())} water cells, "
              f"{len(dropped):,} cell-months outside them")

    out = pd.concat(parts, ignore_index=True)
    OUT.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT / "vessel_presence.csv", index=False)
    print(f"\nWrote {OUT / 'vessel_presence.csv'} with {len(out):,} rows")


if __name__ == "__main__":
    main()
