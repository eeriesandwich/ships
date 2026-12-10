"""Build the magnifying lenses for the Tableau map from the Global Fishing Watch grids.

Run after prep/11_download_gfw_presence.py (no token needed, nothing is downloaded):

    py prep/13_build_lenses.py

Each choke point gets a lens: the heat map cells within a radius of the strait are
enlarged and moved to a clear patch of map nearby, cut to a circle, with a frame
and a connector line back to the strait. Everything is computed in Web Mercator,
the projection Tableau's maps use, so lenses come out round on screen and the
cells tile without gaps.

Outputs in data/tableau/:
  lens_geometry.geojson   static shapes, one feature each:
                          kind = cell (cell_id), disc, frame, connector
  lens_cells_monthly.csv  cell_id, chokepoint, month, vessels, baseline_vessels,
                          pct_vs_baseline, coverage_index, change
  change     ships against the same month of 2019 to 2022 after dividing by the
             year's coverage index, in %, capped at -100..+100, empty where the
             seasonal baseline is under MIN_BASELINE ships

Coverage drift: GFW counts at the same straits rise against PortWatch transits by
a few % a year (better AIS reception, ships lingering longer). The coverage index
is, per year, the median across choke points of (GFW ships / PortWatch transits),
scaled so 2019 to 2022 = 1. Hormuz is left out of the median: its 2026 ratio is
driven by the war (ships waiting in the box while transits stop).

In Tableau, relate the two on cell_id, colour the cells by change, and put month
on the Pages shelf. The map must be locked (Map > Map Options, untick pan and zoom)
so the lenses stay where they are placed. Lens layout is set in LENSES below.

Data: Powered by Global Fishing Watch (CC BY-NC 4.0). See data/tableau/GFW_LICENSE.md.
"""
import json
import math
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "out" / "vessel_presence.csv"
TAB = ROOT / "data" / "tableau"
CHOKE = TAB / "chokepoints.csv"

CELL = 0.1          # GFW grid step in degrees
DAILY = TAB / "chokepoints_daily.csv"
MIN_BASELINE = 2.0  # cells with fewer ships in a normal month are too noisy to colour

# focus: (lon, lat) the lens centres on; r: radius shown, in degrees of latitude
# at: (lon, lat) where the lens is drawn on the world map; R: lens radius there,
# in Mercator degrees (one degree of longitude = one unit everywhere)
LENSES = {
    "panama":            dict(focus=(-79.70, 9.10),  r=0.45, at=(-97.0, 0.0),   R=8.0),
    "turkish_straits":   dict(focus=(27.80, 40.70),  r=1.80, at=(8.0, 52.0),    R=8.0),
    "suez":              dict(focus=(32.45, 30.45),  r=1.10, at=(8.0, 30.0),    R=8.0),
    "bab_el_mandeb":     dict(focus=(43.40, 12.80),  r=1.90, at=(58.0, 2.0),    R=8.0),
    "hormuz":            dict(focus=(56.30, 26.20),  r=1.90, at=(68.0, 42.0),   R=8.0),
    "malacca":           dict(focus=(102.80, 1.90),  r=1.40, at=(100.0, 18.0),  R=8.0),
    "cape_of_good_hope": dict(focus=(20.00, -35.00), r=2.80, at=(0.0, -32.0),   R=8.0),
}


def merc(lat):
    return math.degrees(math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)))


def unmerc(y):
    return math.degrees(2 * math.atan(math.exp(math.radians(y))) - math.pi / 2)


def mapper(cfg):
    fx, fy = cfg["focus"]
    k = cfg["R"] / cfg["r"]
    cx, cy = cfg["at"][0], merc(cfg["at"][1])
    c = math.cos(math.radians(fy))

    def to_map(lon, lat):
        return [round(cx + k * (lon - fx) * c, 5), round(unmerc(cy + k * (lat - fy)), 5)]

    def inside(lon, lat):
        return math.hypot((lon - fx) * c, lat - fy) <= cfg["r"]

    return to_map, inside, (cx, cy)


def circle(cx, cy, R, n=180):
    pts = [[round(cx + R * math.cos(2 * math.pi * i / n), 5),
            round(unmerc(cy + R * math.sin(2 * math.pi * i / n)), 5)] for i in range(n)]
    return pts + [pts[0]]


def main():
    d = pd.read_csv(SRC)
    d = d[d.water_cell == 1]
    coords = {}
    if CHOKE.exists():
        for r in pd.read_csv(CHOKE).itertuples():
            coords[r.chokepoint] = (float(r.lon), float(r.lat))

    feats, keep = [], []
    for cp, cfg in LENSES.items():
        to_map, inside, (cx, cy) = mapper(cfg)
        R = cfg["R"]
        cells = d[d.chokepoint == cp][["lat", "lon"]].drop_duplicates()
        cells = cells[[inside(lo, la) for la, lo in zip(cells.lat, cells.lon)]]
        for la, lo in zip(cells.lat, cells.lon):
            cid = f"{cp}|{la:.1f}|{lo:.1f}"
            h = CELL / 2
            ring = [to_map(lo - h, la - h), to_map(lo + h, la - h), to_map(lo + h, la + h),
                    to_map(lo - h, la + h), to_map(lo - h, la - h)]
            feats.append({"type": "Feature",
                          "properties": {"kind": "cell", "chokepoint": cp, "cell_id": cid},
                          "geometry": {"type": "Polygon", "coordinates": [ring]}})
            keep.append((cp, la, lo, cid))
        disc = circle(cx, cy, R)
        feats.append({"type": "Feature", "properties": {"kind": "disc", "chokepoint": cp, "cell_id": ""},
                      "geometry": {"type": "Polygon", "coordinates": [disc]}})
        feats.append({"type": "Feature", "properties": {"kind": "frame", "chokepoint": cp, "cell_id": ""},
                      "geometry": {"type": "LineString", "coordinates": disc}})
        if cp in coords:
            sx, sy = coords[cp][0], merc(coords[cp][1])
            dist = math.hypot(sx - cx, sy - cy)
            ex, ey = cx + R * (sx - cx) / dist, cy + R * (sy - cy) / dist
            line = [[round(sx + (ex - sx) * t / 20, 5), round(unmerc(sy + (ey - sy) * t / 20), 5)]
                    for t in range(21)]
            feats.append({"type": "Feature", "properties": {"kind": "connector", "chokepoint": cp, "cell_id": ""},
                          "geometry": {"type": "LineString", "coordinates": line}})
        print(f"{cp:18s} {len(cells):4d} cells, magnified x{R / cfg['r']:.1f}")

    TAB.mkdir(parents=True, exist_ok=True)
    with open(TAB / "lens_geometry.geojson", "w", encoding="utf-8") as fh:
        json.dump({"type": "FeatureCollection", "features": feats}, fh)

    # Coverage index per year (see docstring)
    d["year"] = d.month.str[:4]
    gfw = d.groupby(["chokepoint", "year"]).vessels.sum()
    pw = pd.read_csv(DAILY, usecols=["date", "chokepoint", "n_total"])
    pw = pw[pw.date.str[:7] <= d.month.max()]
    pw = pw.assign(year=pw.date.str[:4]).groupby(["chokepoint", "year"]).n_total.sum()
    ratio = (gfw / pw).unstack()
    ratio = ratio.div(ratio[["2019", "2020", "2021", "2022"]].mean(axis=1), axis=0)
    index = ratio.drop(index="hormuz", errors="ignore").median().round(3)
    print("\ncoverage index by year:", index.to_dict())

    k = pd.DataFrame(keep, columns=["chokepoint", "lat", "lon", "cell_id"])
    m = d.merge(k, on=["chokepoint", "lat", "lon"])
    m["coverage_index"] = m.year.map(index).fillna(1.0)
    adj = m.vessels / m.coverage_index
    pct = 100 * (adj / m.baseline_vessels - 1)
    m["change"] = pct.clip(-100, 100).where(m.baseline_vessels >= MIN_BASELINE).round(1)
    out = m[["cell_id", "chokepoint", "month", "vessels", "baseline_vessels", "pct_vs_baseline",
             "coverage_index", "change"]]
    out.to_csv(TAB / "lens_cells_monthly.csv", index=False)
    print(f"\nlens_geometry.geojson  {len(feats)} features")
    print(f"lens_cells_monthly.csv {len(out):,} rows")


if __name__ == "__main__":
    main()
