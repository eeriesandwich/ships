"""Count ships crossing each choke point with Global Fishing Watch AIS data.

Run on your own computer, from the project folder, with GFW_TOKEN set:

    py prep/12_download_gfw_gates.py --test   # one quarter at Hormuz, prints the columns
    py prep/12_download_gfw_gates.py          # all seven gates, June 2023 to November 2026

A gate is a narrow box laid across the shipping lane (GATES in gfw_common.py).
The report is requested with the whole box as one area, daily, one row per
ship, and only ships moving at 2 knots or more, so ships at anchor inside the
box are not counted. One request per gate and quarter, cached under
data/raw/gfw/.

Outputs in data/out/:
  gate_daily.csv    chokepoint, date, vessel_type, ships
                    vessel_type: tanker, cargo, passenger, other (from GFW gear_type)
                    ships = distinct ships under way inside the gate that day,
                    which approximates daily transits (cross-check: PortWatch)
  gate_monthly.csv  chokepoint, month, vessel_type, ship_days, distinct_ships
  gate_check.csv    monthly GFW gate count next to PortWatch transits, with the ratio

Licence and attribution: see gfw_common.py.
"""
import argparse
import csv
import time

import pandas as pd

from gfw_common import GATES, MOVING, OUT, RAW, ROOT, add_months, months, read_zip, report, token


# GFW gear_type values grouped for the dashboard
TYPE_GROUP = {
    "TANKER": "tanker",
    "CARGO": "cargo",
    "CARGO_OR_TANKER": "cargo",
    "BUNKER": "tanker",
    "CARRIER": "cargo",
    "PASSENGER": "passenger",
}


GATE_FIRST = "2023-06"  # gate counts keep their original range; the heat maps go back to 2019


def quarters():
    ms = months(GATE_FIRST)
    return [ms[i] for i in range(0, len(ms), 3)]


def fetch(tok, cp, bbox, start, use_filter):
    end = min(add_months(start, 3), add_months(months()[-1], 1))
    tag = "moving" if use_filter else "all"
    cache = RAW / f"gate_{cp}_{tag}_{start}.zip"
    if cache.exists():
        return cache.read_bytes()
    print(f"  fetching {cp} {start} to {end} ({tag})")
    params = {
        "temporal-resolution": "DAILY",
        "group-by": "VESSEL_ID",
        "datasets[0]": "public-global-presence:latest",
        "date-range": f"{start}-01,{end}-01",
        "format": "CSV",
        "spatial-aggregation": "true",
    }
    if use_filter:
        params["filters[0]"] = MOVING
    blob = report(tok, bbox, params)
    cache.write_bytes(blob)
    time.sleep(1)
    return blob


def type_column(df):
    # gear_type separates TANKER from CARGO; vessel_type lumps tankers into
    # OTHER_NON_FISHING, so gear_type comes first.
    for c in ("gear_type", "vessel_type", "vesseltype", "shiptype", "type"):
        if c in df.columns:
            return c
    return None


def id_column(df):
    for c in ("vessel_id", "vesselid", "vessel_ids", "mmsi"):
        if c in df.columns:
            return c
    raise RuntimeError(f"No vessel id column. Got: {list(df.columns)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--no-speed-filter", action="store_true",
                    help="use if the API rejects the speed filter")
    args = ap.parse_args()
    tok = token()
    RAW.mkdir(parents=True, exist_ok=True)
    use_filter = not args.no_speed_filter

    if args.test:
        blob = fetch(tok, "hormuz", GATES["hormuz"], "2026-01", use_filter)
        df = read_zip(blob)
        print("columns:", list(df.columns))
        print(df.head(5).to_string(index=False))
        tc = type_column(df)
        if tc:
            print(df[tc].value_counts().head(10).to_string())
        return

    rows = []
    for cp, bbox in GATES.items():
        print(cp)
        for q in quarters():
            df = read_zip(fetch(tok, cp, bbox, q, use_filter))
            if df.empty:
                continue
            ic, tc = id_column(df), type_column(df)
            df = df.rename(columns={"time_range": "date"})
            raw_type = df[tc].fillna("INSUFFICIENT_DATA") if tc else pd.Series("all", index=df.index)
            df["vessel_type"] = raw_type.map(TYPE_GROUP).fillna("other")
            df["chokepoint"] = cp
            rows.append(df[["chokepoint", "date", "vessel_type", ic]].rename(columns={ic: "vessel_id"}))

    v = pd.concat(rows, ignore_index=True).drop_duplicates()
    v["date"] = v["date"].astype(str).str[:10]
    v["month"] = v["date"].str[:7]

    daily = v.groupby(["chokepoint", "date", "vessel_type"]).vessel_id.nunique().reset_index(name="ships")
    monthly = v.groupby(["chokepoint", "month", "vessel_type"]).agg(
        ship_days=("vessel_id", "size"), distinct_ships=("vessel_id", "nunique")).reset_index()
    daily.to_csv(OUT / "gate_daily.csv", index=False)
    monthly.to_csv(OUT / "gate_monthly.csv", index=False)
    print(f"gate_daily.csv   {len(daily):,} rows")
    print(f"gate_monthly.csv {len(monthly):,} rows")

    # Cross-check against PortWatch transits, month by month
    pw_path = ROOT / "data" / "tableau" / "chokepoints_daily.csv"
    if pw_path.exists():
        pw = pd.read_csv(pw_path, usecols=["date", "chokepoint", "n_total"])
        pw["month"] = pw.date.astype(str).str[:7]
        pwm = pw.groupby(["chokepoint", "month"]).n_total.sum().reset_index(name="portwatch_transits")
        g = monthly.groupby(["chokepoint", "month"]).ship_days.sum().reset_index(name="gfw_ship_days")
        chk = g.merge(pwm, on=["chokepoint", "month"], how="left")
        chk["ratio_gfw_to_portwatch"] = (chk.gfw_ship_days / chk.portwatch_transits).round(2)
        chk.to_csv(OUT / "gate_check.csv", index=False)
        print("\nMedian ratio of GFW gate count to PortWatch transits:")
        print(chk.groupby("chokepoint").ratio_gfw_to_portwatch.median().round(2).to_string())


if __name__ == "__main__":
    main()
