"""Compute a sea route for every port pair, which choke points it passes, and diversion routes.

Uses the searoute package (shortest path on a global maritime network built from Eurostat's
MARNET data). If it is missing, the script installs it with pip on the first run.

For each export port and import port pair in data/out/lane_ports.csv:
  base      the shortest route; the North West Passage is excluded, as in searoute's default
  red_sea   the route with Suez and Bab el-Mandeb closed, for pairs whose base route uses either
            (ships then go round the Cape of Good Hope)
  panama    the route with the Panama Canal closed, for pairs whose base route uses it
Iron ore and bauxite move on Capesize and larger ships that cannot use the Panama Canal and in
practice sail laden round the Cape rather than through Suez (draft and canal fees), so their
routes are computed with Panama and Suez closed (vessel_class "capesize"). This is an
assumption, stated on the methodology page. Crude also avoids Panama (vessel_class
"crude_tanker"): long-haul crude moves on VLCCs that cannot use the canal, so US Gulf crude to
Asia goes round the Cape; crude loaded in the Americas for ports east of 30 degrees east
also avoids Suez (vessel_class "crude_vlcc_americas_east"), since a laden VLCC cannot transit
it; lanes to or from Panama itself are exempt; all other cargo uses
vessel_class "other". When a closure leaves no sea route at all (Gulf to Aqaba with the Red
Sea shut, for example), the scenario row is kept with no distance and no_alternative = 1.
Hormuz and the Turkish Straits have no alternative sea route for ports behind them, so no
diversion scenario is computed; the closure there stops the flow instead.

Run from the project folder:
    python prep\\09_build_routes.py

Writes
  data/out/routes.csv       one row per port pair, vessel class and scenario: distance, passages, and a 0/1
                            column for each of the six project choke points
  data/out/lane_routes.csv  the join key: commodity and country pair to port pair and vessel class
  data/out/route_paths.csv  path points for Tableau (one row per point, in order), for the
                            pairs that together carry 95% of seaborne volume; other pairs are
                            drawn as straight port-to-port lines or left out, as the
                            dashboard decides
Paths are thinned to at most 60 points per route to keep the Tableau file small.

Source for the network: searoute (github.com/genthalili/searoute-py), based on Eurostat MARNET.
"""
import csv
from collections import defaultdict
from pathlib import Path

try:
    import searoute as sr
except ImportError:
    # First run on a new computer: install the routing package, then carry on
    import subprocess
    import sys
    print("Installing searoute (one time)...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "searoute"])
    import searoute as sr

ROOT = Path(__file__).resolve().parent.parent
PORTS = ROOT / "data" / "out" / "lane_ports.csv"
ROUTES = ROOT / "data" / "out" / "routes.csv"
PATHS = ROOT / "data" / "out" / "route_paths.csv"
LANE_ROUTES = ROOT / "data" / "out" / "lane_routes.csv"

CHOKEPOINTS = {
    "ormuz": "hormuz",
    "babalmandab": "bab_el_mandeb",
    "suez": "suez",
    "panama": "panama",
    "bosporus": "turkish_straits",
    "south_africa": "cape_of_good_hope",
    "malacca": "malacca",
}
BASE_RESTRICT = ["northwest"]
SCENARIOS = {
    "red_sea": (["suez", "babalmandab"], {"suez", "babalmandab"}),
    "panama": (["panama"], {"panama"}),
}
CAPESIZE_HS = {"2601", "2606"}
CRUDE_HS = {"2709"}
PATH_SHARE = 0.95
MAX_POINTS = 60


def route(a, b, restrictions):
    r = sr.searoute(a, b, restrictions=BASE_RESTRICT + restrictions, return_passages=True)
    passages = r.properties.get("traversed_passages") or []
    length = r.properties.get("length") or 0
    blocked = set(restrictions) & set(passages)
    if length <= 0 or blocked:
        return None, [], []
    return length, passages, r.geometry["coordinates"]


def thin(coords):
    if len(coords) <= MAX_POINTS:
        return coords
    step = (len(coords) - 1) / (MAX_POINTS - 1)
    return [coords[round(i * step)] for i in range(MAX_POINTS)]


def main():
    pairs, volume, lane_keys = {}, defaultdict(float), []
    for r in csv.DictReader(open(PORTS, newline="", encoding="utf-8")):
        if r["commodity_hs"] in CAPESIZE_HS:
            vclass = "capesize"
        elif r["commodity_hs"] in CRUDE_HS and "PAN" not in (r["exporter_iso3"], r["importer_iso3"]):
            # Crude loaded in the Americas for the East goes on VLCCs round the Cape
            west = float(r["export_lon"]) < -30 and float(r["import_lon"]) > 30
            vclass = "crude_vlcc_americas_east" if west else "crude_tanker"
        else:
            vclass = "other"
        key = (r["export_portid"], r["import_portid"], vclass)
        lane_keys.append({"commodity_hs": r["commodity_hs"], "exporter_iso3": r["exporter_iso3"],
                          "importer_iso3": r["importer_iso3"], "export_portid": key[0],
                          "import_portid": key[1], "vessel_class": vclass})
        if key[0] == key[1]:
            continue
        pairs[key] = ([float(r["export_lon"]), float(r["export_lat"])],
                      [float(r["import_lon"]), float(r["import_lat"])],
                      r["export_port"], r["import_port"])
        volume[key] += float(r["sea_mt_all_years"])

    ranked = sorted(volume, key=lambda k: -volume[k])
    total, running, with_path = sum(volume.values()), 0.0, set()
    for k in ranked:
        if running >= PATH_SHARE * total:
            break
        with_path.add(k)
        running += volume[k]

    route_rows, path_rows, failed = [], [], []
    for n, key in enumerate(ranked, 1):
        a, b, an, bn = pairs[key]
        extra = {"capesize": ["panama", "suez"], "crude_tanker": ["panama"],
                 "crude_vlcc_americas_east": ["panama", "suez"]}.get(key[2], [])
        try:
            base = route(a, b, extra)
            if base[0] is None:
                failed.append((key, "no base route"))
                continue
        except Exception as err:  # the network can fail to connect very small or inland ports
            failed.append((key, str(err)[:80]))
            continue
        todo = [("base", base)]
        for name, (restrict, trigger) in SCENARIOS.items():
            if trigger & set(base[1]):
                try:
                    todo.append((name, route(a, b, extra + restrict)))
                except Exception as err:
                    failed.append((key + (name,), str(err)[:80]))
        for scenario, (length, passages, coords) in todo:
            row = {"export_portid": key[0], "import_portid": key[1], "vessel_class": key[2],
                   "export_port": an, "import_port": bn, "scenario": scenario,
                   "length_km": "" if length is None else round(length),
                   "no_alternative": int(length is None),
                   "passages": ";".join(passages)}
            for p, col in CHOKEPOINTS.items():
                row["via_" + col] = int(p in passages)
            route_rows.append(row)
            if key in with_path:
                for i, (lon, lat) in enumerate(thin(coords)):
                    path_rows.append({"export_portid": key[0], "import_portid": key[1],
                                      "vessel_class": key[2], "scenario": scenario, "point_order": i,
                                      "lat": round(lat, 4), "lon": round(lon, 4)})
        if n % 2000 == 0:
            print("  %d of %d pairs" % (n, len(ranked)))

    with open(ROUTES, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(route_rows[0]))
        w.writeheader()
        w.writerows(route_rows)
    with open(PATHS, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(path_rows[0]))
        w.writeheader()
        w.writerows(path_rows)
    with open(LANE_ROUTES, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(lane_keys[0]))
        w.writeheader()
        w.writerows(lane_keys)
    print("Routes: %d rows for %d port pairs; paths for %d pairs (%.0f%% of volume), %d points"
          % (len(route_rows), len(pairs), len(with_path), 100 * running / total, len(path_rows)))
    if failed:
        print("Failed: %d, for example %s" % (len(failed), failed[:3]))


if __name__ == "__main__":
    main()
