"""Write the tidy tables the Tableau workbook reads, into data/tableau/.

Run from the project folder after scripts 01 to 09:
    python prep\\10_export_tableau.py

Tables
  lanes.csv              one row per year, commodity, exporter and importer: tonnes, sea tonnes,
                         ports with coordinates, route distance, a 0/1 column per choke point
                         for the normal route and for the Red Sea and Panama diversions, and
                         the ship size assumed for the lane with that size's average age
  route_paths.csv        path points for the flow lines (route_key, scenario, point_order)
  chokepoints.csv        the seven choke points with coordinates and normal importance:
                         seaborne tonnage of the eight commodities on normal routes through
                         each one in 2023 (normal_mt) and its share of the total (normal_share_pct)
  chokepoints_daily.csv  daily PortWatch transits, a 7-day average, change against the same
                         month of 2019 to 2022, and the Red Sea diversion share
  events.csv             the events table with choke point coordinates
  route_rates.csv        weekly Baltic Exchange route rates around the events (hand-collected)
  fleet_age.csv          average age by ship size (world) and CMB.TECH's own ships
  cmb_tech_vessels.csv   CMB.TECH vessels mapped to ship sizes, with age
  vessel_presence.csv    Global Fishing Watch ships per 0.1 degree cell and month around each
                         choke point, water cells only, with change against a baseline
  gate_daily.csv         Global Fishing Watch ships under way crossing each choke point, per day
  gate_monthly.csv       the same per month: ship-days and distinct ships, by vessel type

Global Fishing Watch data: "Powered by Global Fishing Watch." (CC BY-NC 4.0), shown on the
dashboard footer and the methodology page.

Ship size per lane is an assumption, stated on the methodology page:
  crude      VLCC if the normal route is 9,000 km or longer, Suezmax from 3,500 km,
             otherwise Aframax/LR2
  products   Aframax/LR2 (LR2) from 9,000 km, otherwise MR
  iron ore, bauxite   Capesize
  coal       Capesize from 7,000 km, otherwise Panamax/Kamsarmax
  grains and soybeans Panamax/Kamsarmax from 8,000 km, otherwise Supramax/Ultramax

Red Sea diversion share: 1 minus the 7-day average of Suez transits divided by the average
for 1 January to 31 October 2023, kept between 0 and 1. The dashboard can blend each lane's
normal and Red Sea routes with it instead of switching all traffic at once.
"""
import csv
import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "out"
RAW = ROOT / "data" / "raw"
MANUAL = ROOT / "data" / "manual"
TAB = ROOT / "data" / "tableau"
PARENT_FLEET = ROOT.parent / "data" / "fleet"

CHOKEPOINTS = {
    "chokepoint6": ("hormuz", "Strait of Hormuz"),
    "chokepoint4": ("bab_el_mandeb", "Bab el-Mandeb"),
    "chokepoint1": ("suez", "Suez Canal"),
    "chokepoint2": ("panama", "Panama Canal"),
    "chokepoint3": ("turkish_straits", "Turkish Straits (Bosporus)"),
    "chokepoint7": ("cape_of_good_hope", "Cape of Good Hope"),
    "chokepoint5": ("malacca", "Malacca Strait"),
}
CP_COLS = [c for c, _ in CHOKEPOINTS.values()]
CMB_SEGMENT = {"VLCC": "VLCC", "Suezmax": "Suezmax", "Capesize": "Capesize",
               "Newcastlemax": "Capesize", "Kamsarmax": "Panamax/Kamsarmax",
               "Kamsarmax 1C": "Panamax/Kamsarmax", "Panamax 1C": "Panamax/Kamsarmax"}
REDSEA_BASE = ("2023-01-01", "2023-10-31")
NORMAL_YEAR = "2023"  # base routes ignore disruptions, so any year is "normal"; 2023 is the last full year before the Red Sea and Hormuz events


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def read(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write(name, rows, fields=None):
    TAB.mkdir(parents=True, exist_ok=True)
    fields = fields or list(rows[0].keys())
    with open(TAB / name, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print("%-22s %7d rows" % (name, len(rows)))
    return len(rows)


def segment_for(hs, km):
    if hs == "2709":
        return "VLCC" if km >= 9000 else ("Suezmax" if km >= 3500 else "Aframax/LR2")
    if hs == "2710":
        return "Aframax/LR2" if km >= 9000 else "MR"
    if hs in ("2601", "2606"):
        return "Capesize"
    if hs == "2701":
        return "Capesize" if km >= 7000 else "Panamax/Kamsarmax"
    return "Panamax/Kamsarmax" if km >= 8000 else "Supramax/Ultramax"


def main():
    counts = {}

    # Fleet age by segment (world) and CMB.TECH
    seg_rows = read(MANUAL / "fleet_age_segments.csv")
    seg_age = {r["segment"]: r for r in seg_rows}
    vessels = []
    fleet_files = sorted(PARENT_FLEET.glob("cmb-tech-fleet-export-*.csv")) if PARENT_FLEET.exists() else []
    if fleet_files:
        for x in read(fleet_files[-1]):
            s = CMB_SEGMENT.get(x["Type"])
            if not s or not x["Built"].isdigit():
                continue
            built = int(x["Built"])
            vessels.append({"vessel": x["Name"], "imo": x["Imo"], "cmb_type": x["Type"],
                            "segment": s, "built": built, "age_2026": 2026 - built,
                            "status": "on order" if built > 2026 else "in service",
                            "interest_pct": x["Interest"]})
    cmb = defaultdict(list)
    for v in vessels:
        if v["status"] == "in service":
            cmb[v["segment"]].append(v["age_2026"])
    fleet_rows = []
    for r in seg_rows:
        ages = cmb.get(r["segment"], [])
        fleet_rows.append(dict(r, cmb_tech_vessels_in_service=len(ages),
                               cmb_tech_avg_age_2026=round(sum(ages) / len(ages), 1) if ages else ""))
    counts["fleet_age.csv"] = write("fleet_age.csv", fleet_rows)
    if vessels:
        counts["cmb_tech_vessels.csv"] = write("cmb_tech_vessels.csv", vessels)
    else:
        print("CMB.TECH fleet export not found under %s; overlay skipped" % PARENT_FLEET)

    # Routes per port pair and scenario
    routes = defaultdict(dict)
    for r in read(OUT / "routes.csv"):
        routes[(r["export_portid"], r["import_portid"], r["vessel_class"])][r["scenario"]] = r
    lane_key = {(r["commodity_hs"], r["exporter_iso3"], r["importer_iso3"]):
                (r["export_portid"], r["import_portid"], r["vessel_class"])
                for r in read(OUT / "lane_routes.csv")}
    ports = {(r["commodity_hs"], r["exporter_iso3"], r["importer_iso3"]): r
             for r in read(OUT / "lane_ports.csv")}

    lanes = []
    for l in read(OUT / "tradelanes_modes.csv"):
        k = (l["commodity_hs"], l["exporter_iso3"], l["importer_iso3"])
        row = {f: l[f] for f in ("year", "commodity_hs", "commodity", "exporter_iso3", "exporter",
                                 "importer_iso3", "importer", "weight_mt_used", "sea_share",
                                 "sea_mt", "mode", "mode_basis", "source", "flag")}
        p, key = ports.get(k), lane_key.get(k)
        rt = routes.get(key, {}) if key else {}
        base = rt.get("base")
        row["mapped"] = int(bool(p and base))
        if p:
            for f in ("export_port", "export_lat", "export_lon", "import_port", "import_lat", "import_lon"):
                row[f] = p[f]
        if key:
            row["route_key"] = "|".join(key)
            row["vessel_class"] = key[2]
        if base:
            km = num(base["length_km"])
            row["base_length_km"] = base["length_km"]
            for c in CP_COLS:
                row["base_via_" + c] = base["via_" + c]
            for scen in ("red_sea", "panama"):
                s = rt.get(scen)
                if s:
                    row[scen + "_length_km"] = s["length_km"]
                    row[scen + "_no_alternative"] = s["no_alternative"]
                    for c in CP_COLS:
                        row[scen + "_via_" + c] = s["via_" + c]
                else:  # the closure does not touch this lane: same as the normal route
                    row[scen + "_length_km"] = base["length_km"]
                    row[scen + "_no_alternative"] = 0
                    for c in CP_COLS:
                        row[scen + "_via_" + c] = base["via_" + c]
            seg = segment_for(l["commodity_hs"], km)
            row["fleet_segment"] = seg
            row["segment_avg_age_years"] = seg_age.get(seg, {}).get("avg_age_years", "")
        lanes.append(row)
    fields = (["year", "commodity_hs", "commodity", "exporter_iso3", "exporter", "importer_iso3",
               "importer", "weight_mt_used", "sea_share", "sea_mt", "mode", "mode_basis", "source",
               "flag", "mapped", "export_port", "export_lat", "export_lon", "import_port",
               "import_lat", "import_lon", "route_key", "vessel_class", "base_length_km"]
              + ["base_via_" + c for c in CP_COLS]
              + [s + suffix for s in ("red_sea", "panama")
                 for suffix in (["_length_km", "_no_alternative"] + ["_via_" + c for c in CP_COLS])]
              + ["fleet_segment", "segment_avg_age_years"])
    counts["lanes.csv"] = write("lanes.csv", lanes, fields)

    paths = [{"route_key": "|".join((r["export_portid"], r["import_portid"], r["vessel_class"])),
              "scenario": r["scenario"], "point_order": r["point_order"],
              "lat": r["lat"], "lon": r["lon"]} for r in read(OUT / "route_paths.csv")]
    counts["route_paths.csv"] = write("route_paths.csv", paths)

    # Choke points
    cp_info = {r["portid"]: r for r in read(RAW / "chokepoints_all.csv") if r["portid"] in CHOKEPOINTS}
    cps = [{"portid": pid, "chokepoint": CHOKEPOINTS[pid][0], "name": CHOKEPOINTS[pid][1],
            "lat": cp_info[pid]["lat"], "lon": cp_info[pid]["lon"],
            "status_logic": "inverted: more traffic means diversion elsewhere" if pid == "chokepoint7" else "normal"}
           for pid in CHOKEPOINTS if pid in cp_info]
    # Normal importance, for the outer (ghost) circle: share of seaborne tonnage of the
    # eight commodities whose normal route passes the choke point, in NORMAL_YEAR.
    # Shares do not add up to 100%: one cargo can pass two choke points.
    yr = [l for l in lanes if l["year"] == NORMAL_YEAR]
    total = sum(num(l["sea_mt"]) for l in yr)
    for c in cps:
        mt = sum(num(l["sea_mt"]) for l in yr if str(l.get("base_via_" + c["chokepoint"])) == "1")
        c["normal_year"] = NORMAL_YEAR
        c["normal_mt"] = round(mt, 1)
        c["normal_share_pct"] = round(100 * mt / total, 1) if total else ""
    counts["chokepoints.csv"] = write("chokepoints.csv", cps)
    coords = {c["chokepoint"]: (c["lat"], c["lon"]) for c in cps}

    daily = [r for r in read(RAW / "portwatch_daily.csv") if r["portid"] in CHOKEPOINTS]
    by_cp = defaultdict(dict)
    for r in daily:
        by_cp[r["portid"]][r["date"]] = r
    month_base = defaultdict(list)
    for pid, days in by_cp.items():
        for d, r in days.items():
            if "2019-01-01" <= d <= "2022-12-31":
                month_base[(pid, d[5:7])].append(num(r["n_total"]))
    month_avg = {k: sum(v) / len(v) for k, v in month_base.items()}

    def avg7(pid, d):
        day = date.fromisoformat(d)
        vals = [num(by_cp[pid][(day - timedelta(i)).isoformat()]["n_total"])
                for i in range(7) if (day - timedelta(i)).isoformat() in by_cp[pid]]
        return sum(vals) / len(vals) if vals else None

    suez = by_cp.get("chokepoint1", {})
    base_vals = [num(r["n_total"]) for d, r in suez.items() if REDSEA_BASE[0] <= d <= REDSEA_BASE[1]]
    suez_base = sum(base_vals) / len(base_vals) if base_vals else None
    diversion = {}
    for d in suez:
        a = avg7("chokepoint1", d)
        if a is not None and suez_base and d >= "2023-11-01":
            diversion[d] = round(min(1.0, max(0.0, 1 - a / suez_base)), 3)

    out_daily = []
    for pid, days in by_cp.items():
        cp = CHOKEPOINTS[pid][0]
        for d in sorted(days):
            r = days[d]
            a7 = avg7(pid, d)
            base = month_avg.get((pid, d[5:7]))
            out_daily.append({
                "date": d, "chokepoint": cp, "name": CHOKEPOINTS[pid][1],
                "lat": coords.get(cp, ("", ""))[0], "lon": coords.get(cp, ("", ""))[1],
                "n_total": r["n_total"], "n_tanker": r.get("n_tanker", ""),
                "n_dry_bulk": r.get("n_dry_bulk", ""), "n_container": r.get("n_container", ""),
                "n_general_cargo": r.get("n_general_cargo", ""),
                "capacity": r.get("capacity", ""), "capacity_tanker": r.get("capacity_tanker", ""),
                "capacity_dry_bulk": r.get("capacity_dry_bulk", ""),
                "n_total_7d_avg": round(a7, 2) if a7 is not None else "",
                "baseline_same_month_2019_2022": round(base, 2) if base else "",
                "pct_vs_baseline": round(100 * (a7 / base - 1), 1) if (a7 is not None and base) else "",
                "redsea_diversion_share": diversion.get(d, 0 if d < "2023-11-01" else ""),
            })
    counts["chokepoints_daily.csv"] = write("chokepoints_daily.csv", out_daily)

    ev = []
    for e in read(MANUAL / "events.csv"):
        key = {"Strait of Hormuz": "hormuz", "Bab el-Mandeb": "bab_el_mandeb", "Suez Canal": "suez",
               "Panama Canal": "panama", "Turkish Straits (Bosporus)": "turkish_straits",
               "Cape of Good Hope": "cape_of_good_hope", "Malacca Strait": "malacca"}.get(e["chokepoint"], "")
        e["chokepoint_key"] = key
        e["lat"], e["lon"] = coords.get(key, ("", ""))
        ev.append(e)
    counts["events.csv"] = write("events.csv", ev)
    counts["route_rates.csv"] = write("route_rates.csv", read(MANUAL / "route_rates.csv"))

    # Global Fishing Watch layers (scripts 11 and 12), if they have been run.
    # Heat map cells outside the baseline water cells are dropped: in 2026 they
    # are mostly land positions from GPS jamming around the Gulf.
    gfw = OUT / "vessel_presence.csv"
    if gfw.exists():
        cells = [r for r in read(gfw) if r.get("water_cell") == "1"]
        counts["vessel_presence.csv"] = write("vessel_presence.csv", cells,
            ["chokepoint", "month", "lat", "lon", "vessels", "hours",
             "baseline_vessels", "pct_vs_baseline"])
    else:
        print("vessel_presence.csv not found; run prep/11_download_gfw_presence.py")
    for name in ("gate_daily.csv", "gate_monthly.csv"):
        if (OUT / name).exists():
            counts[name] = write(name, read(OUT / name))
        else:
            print("%s not found; run prep/12_download_gfw_gates.py" % name)

    mapped = sum(num(l["sea_mt"]) for l in lanes if l["mapped"])
    total = sum(num(l["sea_mt"]) for l in lanes)
    print("Sea tonnage on mapped routes: %.1f%%" % (100 * mapped / total))
    with open(TAB / "_manifest.json", "w", encoding="utf-8") as fh:
        json.dump({"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "script": "prep/10_export_tableau.py", "row_counts": counts,
                   "sea_tonnage_mapped_share": round(mapped / total, 4),
                   "redsea_baseline_window": REDSEA_BASE,
                   "suez_baseline_daily_transits": round(suez_base, 2) if suez_base else None},
                  fh, indent=2)


if __name__ == "__main__":
    main()
