"""Compare estimates of Russian exports for the years Russia stopped reporting to UN Comtrade.

Russia reported its own exports to Comtrade up to 2021. From 2022 the only bilateral detail
comes from buyers' reports, which undercount. This script puts four estimates side by side:

  A. comtrade_self     Russia's own report (2018 to 2021 only)
  B. comtrade_buyers   sum of what buyers report importing from Russia (all years)
  C. psd_calendar      USDA PSD total exports, converted from marketing years to calendar years
                       (wheat and maize only; PSD has no coal or oil)
  D. baci              CEPII BACI, which reconciles exporter and buyer reports (HS17, to 2024)

It also writes a lane file where the buyer-reported destination mix is scaled up to the PSD
total, for 2022 onwards.

Files you download by hand first (both free):
  data/raw/psd/   the PSD "Grains" CSV zip from https://apps.fas.usda.gov/psdonline/app/index.html#/app/downloads
                  (any PSD CSV or zip that contains wheat and corn works; the script finds the rows)
  data/raw/baci/  BACI_HS17_V202601.zip from https://www.cepii.fr/DATA_DOWNLOAD/baci/data/BACI_HS17_V202601.zip

Run from the project folder in PowerShell:
    cd "C:\\Users\\Joan Casaramona\\Documents\\Ships\\tableau-shipping-geospatial"
    python prep\\04_russia_estimates.py

The first run reads the full BACI zip (a few minutes) and saves the rows for the six project
commodities to data/raw/baci/baci_hs17_project_commodities.csv. Later runs use that file.

Assumptions, also written to the manifest:
 - Marketing year to calendar year: exports are assumed flat across the months of a
   marketing year. Wheat trade year runs July to June, so calendar year Y takes half of
   MY Y-1 and half of MY Y. Maize trade year runs October to September, so calendar year Y
   takes 9/12 of MY Y-1 and 3/12 of MY Y. The 2018 to 2021 rows, where Russia's own report
   exists, show how well this works.
 - Buyer rows with an implausible value per tonne (more than 5 times above or below the
   commodity-year median) get a weight estimated from value, as in 03_build_tradelanes.py.

Sources: USDA FAS PSD Online; CEPII BACI (Gaulier and Zignago 2010), Etalab Open Licence 2.0;
UN Comtrade.
"""
import csv
import io
import json
import statistics
import sys
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
COMTRADE = RAW / "comtrade"
PSD_DIR = RAW / "psd"
BACI_DIR = RAW / "baci"
BACI_CACHE = BACI_DIR / "baci_hs17_project_commodities.csv"
OUT = ROOT / "data" / "out"

RUSSIA_NUM = "643"
RUSSIA_ISO = "RUS"
YEARS = list(range(2018, 2025))
PROJECT_HS4 = ("1001", "1005", "2601", "2701", "2709", "2710")
COMPARE = {
    "1001": "wheat",
    "1005": "maize",
    "2701": "coal",
    "2709": "crude oil",
}
# PSD commodity name, trade-year start month
PSD = {
    "1001": ("wheat", 7),
    "1005": ("corn", 10),
}
PRICE_BAND = 5.0
MIN_VALUE_USD = 1_000_000


def num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


# ---------------------------------------------------------------- Comtrade

def comtrade_self(code, year):
    path = COMTRADE / ("hs%s_%d.csv" % (code, year))
    if not path.exists():
        return None
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["reporterCode"] == RUSSIA_NUM and r["partnerCode"] == "0":
                kg = num(r["netWgt"])
                return kg / 1e9 if kg > 0 else None
    return None


def comtrade_buyer_rows(code, year):
    """Buyer-reported rows with Russia as partner, weight fixed for price outliers (Mt)."""
    path = COMTRADE / ("hs%s_%d_imports.csv" % (code, year))
    if not path.exists():
        return None
    with open(path, newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["partnerCode"] != "0"]
    prices = []
    for r in rows:
        v, t = num(r["primaryValue"]), num(r["netWgt"]) / 1000.0
        if v >= MIN_VALUE_USD and t >= 1000:
            prices.append(v / t)
    median = statistics.median(prices) if prices else None
    out = {}
    for r in rows:
        if r["partnerCode"] != RUSSIA_NUM:
            continue
        iso = r["reporterISO"].strip()
        if len(iso) != 3 or iso.startswith("_"):
            continue
        v, kg = num(r["primaryValue"]), num(r["netWgt"])
        mt = kg / 1e9
        if median and v >= MIN_VALUE_USD:
            if kg <= 0 or not (1 / PRICE_BAND <= (v / (kg / 1000.0)) / median <= PRICE_BAND):
                mt = v / median / 1e6
        if mt > 0:
            name = r["reporterDesc"]
            prev = out.get(iso, (name, 0.0))
            out[iso] = (name, prev[1] + mt)
    return out


# ---------------------------------------------------------------- PSD

def psd_rows():
    """Yield PSD rows as dicts from every CSV or zip found in data/raw/psd/."""
    if not PSD_DIR.exists():
        return
    for path in sorted(PSD_DIR.iterdir()):
        if path.suffix.lower() == ".csv":
            with open(path, newline="", encoding="utf-8-sig") as fh:
                yield from csv.DictReader(fh)
        elif path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as zf:
                for name in zf.namelist():
                    if name.lower().endswith(".csv"):
                        with zf.open(name) as raw:
                            yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))


def psd_russia_exports():
    """Return {hs4: {market_year: Mt}} using the TY Exports attribute, else Exports.

    Where several monthly estimates exist, the latest month is kept.
    """
    wanted = {name: code for code, (name, _) in PSD.items()}
    found = defaultdict(dict)  # (code, attr) -> {my: (stamp, value)}
    attrs_seen = set()
    for r in psd_rows():
        keys = {k.lower(): k for k in r}
        comm = r.get(keys.get("commodity_description", ""), "").strip().lower()
        country = r.get(keys.get("country_name", ""), "").strip().lower()
        attr = r.get(keys.get("attribute_description", ""), "").strip()
        if country != "russia" or comm not in wanted:
            continue
        attrs_seen.add(attr)
        if attr not in ("TY Exports", "Exports"):
            continue
        my = int(num(r.get(keys.get("market_year", ""))))
        stamp = (int(num(r.get(keys.get("calendar_year", ""), 0))), int(num(r.get(keys.get("month", ""), 0))))
        unit = r.get(keys.get("unit_description", ""), "")
        value = num(r.get(keys.get("value", "")))
        if "1000" not in unit:
            sys.exit("Unexpected PSD unit %r for %s; expected (1000 MT)" % (unit, comm))
        slot = found[(wanted[comm], attr)]
        if my not in slot or stamp > slot[my][0]:
            slot[my] = (stamp, value / 1000.0)
    result, used_attr = {}, {}
    for code in PSD:
        for attr in ("TY Exports", "Exports"):
            if found.get((code, attr)):
                result[code] = {my: v for my, (_, v) in found[(code, attr)].items()}
                used_attr[code] = attr
                break
    return result, used_attr, sorted(attrs_seen)


def psd_calendar(code, year, by_my):
    start = PSD[code][1]
    prev_share = (start - 1) / 12.0
    a, b = by_my.get(year - 1), by_my.get(year)
    if a is None or b is None:
        return None
    return prev_share * a + (1 - prev_share) * b


# ---------------------------------------------------------------- BACI

def baci_zip():
    zips = sorted(BACI_DIR.glob("BACI_HS17_V*.zip")) if BACI_DIR.exists() else []
    return zips[-1] if zips else None


def build_baci_cache(path):
    print("Reading %s (one pass, a few minutes)..." % path.name)
    codes = {}
    with zipfile.ZipFile(path) as zf, open(BACI_CACHE, "w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(["t", "k", "i", "j", "v", "q"])
        for name in sorted(zf.namelist()):
            low = name.lower()
            if "country_codes" in low and low.endswith(".csv"):
                with zf.open(name) as raw:
                    for r in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")):
                        codes[r["country_code"]] = (r.get("country_iso3", ""), r.get("country_name", ""))
                continue
            if not (low.startswith("baci_") and low.endswith(".csv")):
                continue
            year = int(name.split("_Y")[1][:4])
            if year not in YEARS:
                continue
            kept = 0
            with zf.open(name) as raw:
                lines = io.TextIOWrapper(raw, encoding="utf-8")
                # Column order is read from the header (the 202601 files use t,i,j,k,v,q)
                header = [h.strip().strip('"') for h in next(lines).rstrip("\n").split(",")]
                pos = {h: header.index(h) for h in ("t", "k", "i", "j", "v", "q")}
                for line in lines:
                    parts = [p.strip().strip('"') for p in line.rstrip("\n").split(",")]
                    if len(parts) < len(header):
                        continue
                    k = parts[pos["k"]].zfill(6)
                    if k[:4] in PROJECT_HS4:
                        writer.writerow([parts[pos["t"]], k, parts[pos["i"]], parts[pos["j"]],
                                         parts[pos["v"]], parts[pos["q"]]])
                        kept += 1
            print("  %s: kept %d rows" % (name, kept))
    with open(BACI_DIR / "baci_country_codes.json", "w", encoding="utf-8") as fh:
        json.dump(codes, fh)


def baci_russia():
    """Return ({(hs4, year): Mt total}, {(hs4, year): {iso3: Mt}})."""
    if not BACI_CACHE.exists():
        z = baci_zip()
        if not z:
            return None, None
        build_baci_cache(z)
    code_file = BACI_DIR / "baci_country_codes.json"
    codes = json.load(open(code_file, encoding="utf-8")) if code_file.exists() else {}
    totals, lanes = defaultdict(float), defaultdict(dict)
    with open(BACI_CACHE, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["i"] != RUSSIA_NUM or r["k"][:4] not in COMPARE:
                continue
            q = num(r["q"])
            if q <= 0:
                continue
            key = (r["k"][:4], int(r["t"]))
            totals[key] += q / 1e6
            iso = codes.get(r["j"], [r["j"]])[0] or r["j"]
            lanes[key][iso] = lanes[key].get(iso, 0.0) + q / 1e6
    return totals, lanes


# ---------------------------------------------------------------- main

def fmt(x, nd=2):
    return "" if x is None else round(x, nd)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    psd, psd_attr, attrs_seen = psd_russia_exports()
    if not psd:
        print("No PSD rows for Russia found in %s. Estimate C will be blank." % PSD_DIR)
        if attrs_seen:
            print("Attributes seen:", attrs_seen)
    baci_tot, baci_lanes = baci_russia()
    if baci_tot is None:
        print("No BACI zip or cache found in %s. Estimate D will be blank." % BACI_DIR)

    rows, scaled = [], []
    for code, label in COMPARE.items():
        for year in YEARS:
            self_mt = comtrade_self(code, year)
            buyers = comtrade_buyer_rows(code, year) or {}
            buyer_mt = sum(v for _, v in buyers.values()) or None
            psd_mt = psd_calendar(code, year, psd[code]) if code in psd else None
            baci_mt = baci_tot.get((code, year)) if baci_tot else None
            ref = self_mt if self_mt else psd_mt
            rows.append({
                "commodity_hs": code,
                "commodity": label,
                "year": year,
                "comtrade_self_mt": fmt(self_mt),
                "comtrade_buyers_mt": fmt(buyer_mt),
                "psd_calendar_mt": fmt(psd_mt),
                "baci_mt": fmt(baci_mt),
                "reference": "comtrade_self" if self_mt else ("psd_calendar" if psd_mt else ""),
                "buyers_vs_reference": fmt(buyer_mt / ref, 3) if (buyer_mt and ref) else "",
                "baci_vs_reference": fmt(baci_mt / ref, 3) if (baci_mt and ref) else "",
            })
            if year >= 2022 and buyers and psd_mt:
                factor = psd_mt / buyer_mt
                b_lanes = baci_lanes.get((code, year), {}) if baci_lanes else {}
                for iso, (name, mt) in sorted(buyers.items(), key=lambda kv: -kv[1][1]):
                    scaled.append({
                        "commodity_hs": code, "commodity": label, "year": year,
                        "exporter_iso3": RUSSIA_ISO, "importer_iso3": iso, "importer": name,
                        "buyer_reported_mt": round(mt, 4),
                        "scaled_to_psd_mt": round(mt * factor, 4),
                        "scale_factor": round(factor, 3),
                        "baci_mt": fmt(b_lanes.get(iso), 4),
                    })

    with open(OUT / "russia_estimates.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    if scaled:
        with open(OUT / "russia_lanes_scaled.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(scaled[0]))
            w.writeheader()
            w.writerows(scaled)

    print()
    print("Russian exports, million tonnes")
    print("%-10s %4s %8s %8s %8s %8s   %s" % ("commodity", "year", "self", "buyers", "PSD", "BACI", "buyers/ref  BACI/ref"))
    for r in rows:
        print("%-10s %4d %8s %8s %8s %8s   %-10s %s" % (
            r["commodity"], r["year"], r["comtrade_self_mt"], r["comtrade_buyers_mt"],
            r["psd_calendar_mt"], r["baci_mt"], r["buyers_vs_reference"], r["baci_vs_reference"]))

    manifest = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "script": "prep/04_russia_estimates.py",
        "psd_attribute_used": psd_attr,
        "psd_market_years": {c: sorted(v) for c, v in psd.items()},
        "baci_source": baci_zip().name if baci_zip() else ("cache" if BACI_CACHE.exists() else None),
        "assumptions": [
            "Marketing-year exports spread evenly over months; wheat trade year Jul-Jun, maize Oct-Sep",
            "Scaled lanes keep the buyer-reported destination mix and scale it to the PSD calendar total",
            "Buyer rows with value per tonne outside 1/5x to 5x the median get weight from value",
        ],
        "outputs": ["data/out/russia_estimates.csv", "data/out/russia_lanes_scaled.csv"],
    }
    with open(OUT / "russia_estimates_manifest.json", "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)


if __name__ == "__main__":
    main()
