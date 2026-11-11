"""Split each trade lane into a seaborne part and an overland part (pipeline, rail, road, river).

Comtrade lanes cover all transport modes. The map should only draw what goes by sea, so this
script gives every lane a sea share. Rules, applied in this order; the first that fits wins:

 1. Corridor table (data/manual/corridors.csv): large mixed corridors with a sourced sea share,
    for example Canada to US crude (mostly pipeline) or Russia to China coal (rail and sea).
 2. Comtrade mode split: where the importer reported its 2023 imports from that exporter by
    transport mode (data/raw/comtrade_modes/), the sea share is taken from that split and used
    for every year. Sea counts "Sea" and "Water"; "Other" is left out of the shares. A split is
    ignored when its rows cover less than half the total, or when it says a non-neighbour
    pair traded mostly overland (the Thailand crude row, for example).
 3. Neighbours where either country is landlocked: overland (Mongolia to China, Kazakhstan to
    Uzbekistan).
 4. Neighbours with coastlines on both sides and no mode data: counted as sea, but flagged, so
    the size of this assumption is visible.
 5. A landlocked country trading with a non-neighbour: counted as sea, flagged as going through
    a transit port (Kazakh crude leaves by pipeline to Novorossiysk and then by tanker).
 6. Everything else: sea.

Run from the project folder after 03_build_tradelanes.py:
    python prep\\06_lane_modes.py

Needs data/raw/reference/countryInfo.txt from GeoNames for the neighbour rules:
    https://download.geonames.org/export/dump/countryInfo.txt  (free, CC BY 4.0)
Without it, rules 3 to 5 are skipped and a warning is printed.

Writes data/out/tradelanes_modes.csv: the lane table plus sea_share, sea_mt, mode, mode_basis
and mode_note.
"""
import csv
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LANES = ROOT / "data" / "out" / "tradelanes.csv"
CORRIDORS = ROOT / "data" / "manual" / "corridors.csv"
MODES_DIR = ROOT / "data" / "raw" / "comtrade_modes"
GEONAMES = ROOT / "data" / "raw" / "reference" / "countryInfo.txt"
OUT = ROOT / "data" / "out" / "tradelanes_modes.csv"

# Landlocked countries (the Caspian states are counted as landlocked for ocean shipping)
LANDLOCKED = set("""
AFG AND ARM AUT AZE BDI BFA BLR BOL BTN BWA CAF CHE CZE ETH HUN KAZ KGZ LAO LIE LSO LUX MDA
MKD MLI MNG MWI NER NPL PRY RWA SMR SRB SSD SVK SWZ TCD TJK TKM UGA UZB VAT XKX ZMB ZWE
""".split())

SEA_CODES = {"2000", "2100"}         # Water, Sea
SKIP_CODES = {"0", "9900"}           # Total, Other (unknown)


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def load_neighbours():
    if not GEONAMES.exists():
        return None
    iso2_to_3, raw = {}, {}
    header = None
    with open(GEONAMES, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("#ISO"):
                header = line.lstrip("#").rstrip("\n").split("\t")
                continue
            if line.startswith("#") or not line.strip() or header is None:
                continue
            row = dict(zip(header, line.rstrip("\n").split("\t")))
            iso2_to_3[row["ISO"]] = row["ISO3"]
            raw[row["ISO3"]] = [n for n in row.get("neighbours", "").split(",") if n]
    return {k: {iso2_to_3[n] for n in v if n in iso2_to_3} for k, v in raw.items()}


def load_corridors():
    table = {}
    if CORRIDORS.exists():
        with open(CORRIDORS, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                key = (r["exporter_iso3"], r["importer_iso3"], r["commodity_hs"])
                table[key] = (float(r["sea_share"]), r["basis"])
    return table


def load_mode_splits():
    """Return {(exporter, importer, hs): (sea_share, measure, coverage)} from the 2023 files."""
    splits = {}
    for path in sorted(MODES_DIR.glob("hs*_imports_modes.csv")) if MODES_DIR.exists() else []:
        hs = path.name[2:6]
        agg = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))  # pair -> mode -> [kg, usd]
        with open(path, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                if r.get("partnerCode") == "0":
                    continue
                pair = (r["partnerISO"], r["reporterISO"])
                cell = agg[pair][r["motCode"]]
                cell[0] += num(r.get("netWgt"))
                cell[1] += num(r.get("primaryValue"))
        for pair, modes in agg.items():
            parts = {m: v for m, v in modes.items() if m not in SKIP_CODES}
            if not parts:
                continue
            total = modes.get("0", [0.0, 0.0])
            idx = 0 if sum(v[0] for v in parts.values()) > 0 and total[0] > 0 else 1
            measure = "weight" if idx == 0 else "value"
            split_sum = sum(v[idx] for v in parts.values())
            if split_sum <= 0 or total[idx] <= 0:
                continue
            coverage = split_sum / total[idx]
            sea = sum(v[idx] for m, v in parts.items() if m in SEA_CODES) / split_sum
            splits[pair + (hs,)] = (sea, measure, coverage)
    return splits


def classify(e, i, hs, corridors, splits, neighbours):
    key = (e, i, hs)
    if key in corridors:
        share, basis = corridors[key]
        return share, "corridor_table", basis[:120]
    is_neighbour = bool(neighbours) and i in neighbours.get(e, set())
    if key in splits:
        sea, measure, coverage = splits[key]
        if coverage < 0.5:
            pass
        elif neighbours is not None and not is_neighbour and sea < 0.5:
            pass  # a non-neighbour pair reported as mostly overland is not plausible
        else:
            return sea, "comtrade_mode_split_2023", "by %s, split covers %.0f%% of the total" % (measure, 100 * coverage)
    if neighbours is None:
        return 1.0, "default_sea", "no neighbour data"
    if is_neighbour and (e in LANDLOCKED or i in LANDLOCKED):
        return 0.0, "landlocked_neighbour", ""
    if is_neighbour:
        return 1.0, "neighbour_assumed_sea", "neighbours with coasts, no mode data: check"
    if e in LANDLOCKED or i in LANDLOCKED:
        return 1.0, "landlocked_via_transit_port", "sea leg through a transit port"
    return 1.0, "default_sea", ""


def main():
    neighbours = load_neighbours()
    if neighbours is None:
        print("No %s: neighbour rules skipped. Download it from" % GEONAMES)
        print("  https://download.geonames.org/export/dump/countryInfo.txt")
    corridors = load_corridors()
    splits = load_mode_splits()
    print("Corridors: %d, Comtrade mode splits: %d pairs" % (len(corridors), len(splits)))

    with open(LANES, newline="", encoding="utf-8") as fh:
        lanes = list(csv.DictReader(fh))
    stats = defaultdict(lambda: defaultdict(float))
    totals = defaultdict(lambda: [0.0, 0.0])
    check = defaultdict(list)
    for r in lanes:
        share, basis, note = classify(r["exporter_iso3"], r["importer_iso3"], r["commodity_hs"],
                                      corridors, splits, neighbours)
        w = num(r["weight_mt_used"])
        r["sea_share"] = round(share, 3)
        r["sea_mt"] = round(w * share, 4)
        r["mode"] = "sea" if share >= 0.95 else ("land" if share <= 0.05 else "mixed")
        r["mode_basis"] = basis
        r["mode_note"] = note
        if r["year"] == "2024":
            stats[r["commodity"]][basis] += w
            totals[r["commodity"]][0] += w
            totals[r["commodity"]][1] += w * share
            if basis == "neighbour_assumed_sea":
                check[r["commodity"]].append((round(w, 1), r["exporter_iso3"] + ">" + r["importer_iso3"]))

    fields = list(lanes[0].keys())
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(lanes)
    print("Wrote %d lanes to %s" % (len(lanes), OUT))
    print()
    print("2024, million tonnes")
    for c, (tot, sea) in totals.items():
        print("%-28s total %7.0f  sea %7.0f (%.0f%%)" % (c, tot, sea, 100 * sea / tot))
        for basis, w in sorted(stats[c].items(), key=lambda kv: -kv[1]):
            print("    %-30s %7.0f" % (basis, w))
        if check[c]:
            print("    largest neighbour pairs assumed sea:", sorted(check[c], reverse=True)[:5])


if __name__ == "__main__":
    main()
