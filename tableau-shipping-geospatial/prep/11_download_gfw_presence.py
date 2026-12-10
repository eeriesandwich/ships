"""Download Global Fishing Watch AIS vessel presence grids around the seven choke points.

Run on your own computer, from the project folder, with GFW_TOKEN set:

    py prep/11_download_gfw_presence.py            # everything (cached months are skipped)
    py prep/11_download_gfw_presence.py --test     # latest month per choke point only

One request per choke point and month, 0.1 degree cells, January 2019 to
November 2026. Each monthly zip is cached under data/raw/gfw/ (git-ignored).

Output: data/out/vessel_presence.csv
    chokepoint, month, lat, lon, hours, vessels, baseline_vessels,
    pct_vs_baseline, water_cell

hours      vessel presence hours in the cell that month
vessels    distinct ships seen in the cell that month. A ship crossing several
           cells is counted in each, so cells must not be added up as "ships".
baseline_vessels  mean of vessels in the same calendar month, 2019 to 2022
           (seasonal baseline, as PortWatch), with absent years as zero
pct_vs_baseline   100 * (vessels / baseline_vessels - 1)
water_cell 1 if the cell had ships in at least half of the 48 baseline months.
           Cells that light up only later are mostly on land, from GPS
           jamming and spoofing during the 2026 Gulf war, and are dropped
           from the Tableau export.

Licence and attribution: see gfw_common.py.
AIS caveat: ships with transponders off are missing, so conflict zones are undercounted.
"""
import argparse
import time

import pandas as pd

from gfw_common import (BASELINE_YEARS, OUT, RAW, REGIONS, add_months, months,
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
    y0, y1 = BASELINE_YEARS
    n_years = int(y1) - int(y0) + 1
    d["moy"] = d.month.str[5:7]
    parts = []
    for cp in REGIONS:
        x = d[d.chokepoint == cp]
        b = x[(x.month.str[:4] >= y0) & (x.month.str[:4] <= y1)]
        # same calendar month, 2019 to 2022, absent years counted as zero
        seas = (b.groupby(["lat", "lon", "moy"]).vessels.sum() / n_years).rename("baseline_vessels").reset_index()
        pres = b.groupby(["lat", "lon"]).size().rename("months_present").reset_index()
        pres["water_cell"] = (pres.months_present >= 12 * n_years / 2).astype(int)
        x = x.merge(seas, on=["lat", "lon", "moy"], how="left").merge(
            pres[["lat", "lon", "water_cell"]], on=["lat", "lon"], how="left")
        x["water_cell"] = x["water_cell"].fillna(0).astype(int)
        x["baseline_vessels"] = x["baseline_vessels"].fillna(0).round(2)
        x["pct_vs_baseline"] = (100 * (x.vessels / x.baseline_vessels - 1)).where(
            x.baseline_vessels > 0).round(1)
        parts.append(x.drop(columns="moy"))
        print(f"{cp:18s} {int(pres.water_cell.sum())} water cells, "
              f"{int((x.water_cell == 0).sum()):,} cell-months outside them")

    out = pd.concat(parts, ignore_index=True)
    OUT.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT / "vessel_presence.csv", index=False)
    print(f"\nWrote {OUT / 'vessel_presence.csv'} with {len(out):,} rows")


if __name__ == "__main__":
    main()
