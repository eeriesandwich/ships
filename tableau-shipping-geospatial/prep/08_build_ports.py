"""Give every seaborne trade lane an export port and an import port.

Default: for each country, the PortWatch port with the most tanker calls (crude and refined
products) or the most dry bulk calls (all other commodities). Overrides in
data/manual/port_overrides.csv (side export or import) replace the default for exporters that ship a commodity from
a different coast or terminal (Saudi crude from Ras Tanura, Russian coal to Asia from
Vostochnyy, US grain to Asia from the Pacific Northwest, and so on). An override can apply to
all partners (*) or to a list of partner countries separated by semicolons.

Run from the project folder after 06_lane_modes.py:
    python prep\\08_build_ports.py

Reads  data/out/tradelanes_modes.csv, data/raw/portwatch_ports.csv, data/manual/port_overrides.csv
Writes data/out/lane_ports.csv   one row per commodity, exporter and importer with sea volume,
                                 with both ports, coordinates and how each port was chosen.
Rows with side "transit" give landlocked and Caspian countries a port in a neighbouring
country (Kazakhstan to Novorossiysk, Czechia to Hamburg); most are marked as assumptions.
Caspian ports are never used, because there is no sea route from them to the ocean.
Countries still without a port get none; those lanes are listed at the end and left off the map.

Source: UN Global Platform; IMF PortWatch (portwatch.imf.org).
"""
import csv
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LANES = ROOT / "data" / "out" / "tradelanes_modes.csv"
PORTS = ROOT / "data" / "raw" / "portwatch_ports.csv"
OVERRIDES = ROOT / "data" / "manual" / "port_overrides.csv"
OUT = ROOT / "data" / "out" / "lane_ports.csv"

TANKER_HS = {"2709", "2710"}


def is_caspian(p):
    """Caspian Sea ports have no sea route to the ocean, so they are never used."""
    return 46 < num(p["lon"]) < 55.5 and 36 < num(p["lat"]) < 47.5 and p["ISO3"] in ("RUS", "KAZ", "AZE", "TKM", "IRN")


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def main():
    ports = list(csv.DictReader(open(PORTS, newline="", encoding="utf-8")))
    by_name, by_name_any = {}, {}
    best = {}  # (iso3, kind) -> port
    for p in ports:
        by_name.setdefault((p["ISO3"], p["portname"]), p)
        by_name_any.setdefault(p["portname"], p)
        if is_caspian(p):
            continue
        for kind, field in (("tanker", "vessel_count_tanker"), ("dry", "vessel_count_dry_bulk")):
            key = (p["ISO3"], kind)
            if num(p[field]) > 0 and (key not in best or num(p[field]) > num(best[key][field])):
                best[key] = p

    overrides = []
    for o in csv.DictReader(open(OVERRIDES, newline="", encoding="utf-8")):
        # Transit rows point to a port in another country (Kazakhstan to Novorossiysk)
        port = by_name.get((o["country_iso3"], o["port_name"])) or by_name_any.get(o["port_name"])
        if port is None:
            print("Override port not found in PortWatch: %s %s" % (o["country_iso3"], o["port_name"]))
            continue
        partners = None if o["partner_iso3"] == "*" else set(o["partner_iso3"].split(";"))
        overrides.append((o["side"], o["country_iso3"], o["commodity_hs"], partners, port, o["note"]))

    def pick(side, iso, hs, partner):
        for s, c, h, partners, port, note in overrides:
            if s == side and c == iso and h == hs and (partners is None or partner in partners):
                return port, "override"
        # Transit ports for landlocked and Caspian countries, first by commodity, then any
        for wanted in (hs, "*"):
            for s, c, h, partners, port, note in overrides:
                if s == "transit" and c == iso and h == wanted:
                    return port, "transit_port"
        kind = "tanker" if hs in TANKER_HS else "dry"
        port = best.get((iso, kind))
        return (port, "busiest_%s_port" % kind) if port else (None, "no_port")

    # Sum sea volume per commodity and country pair over all years, so the port table is
    # one row per pair; the year detail stays in tradelanes_modes.csv.
    pairs = defaultdict(float)
    for r in csv.DictReader(open(LANES, newline="", encoding="utf-8")):
        sea = num(r["sea_mt"])
        if sea > 0 and r["exporter_iso3"] and r["importer_iso3"]:
            pairs[(r["commodity_hs"], r["commodity"], r["exporter_iso3"], r["importer_iso3"])] += sea

    rows, missing = [], defaultdict(float)
    for (hs, label, e, i), sea in pairs.items():
        ep, eb = pick("export", e, hs, i)
        ip, ib = pick("import", i, hs, e)
        if ep is None or ip is None:
            missing[e if ep is None else i] += sea
            continue
        rows.append({
            "commodity_hs": hs, "commodity": label, "exporter_iso3": e, "importer_iso3": i,
            "sea_mt_all_years": round(sea, 3),
            "export_port": ep["portname"], "export_portid": ep["portid"],
            "export_lat": ep["lat"], "export_lon": ep["lon"], "export_port_basis": eb,
            "import_port": ip["portname"], "import_portid": ip["portid"],
            "import_lat": ip["lat"], "import_lon": ip["lon"], "import_port_basis": ib,
        })
    rows.sort(key=lambda r: (r["commodity_hs"], -r["sea_mt_all_years"]))
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    total = sum(pairs.values())
    lost = sum(missing.values())
    print("Wrote %d country pairs to %s" % (len(rows), OUT))
    print("Sea volume without a port, all years: %.0f Mt of %.0f Mt (%.1f%%)" % (lost, total, 100 * lost / total))
    print("Largest:", sorted(((round(v, 1), k) for k, v in missing.items()), reverse=True)[:8])


if __name__ == "__main__":
    main()
