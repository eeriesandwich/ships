"""Build the trade lane table for the Tableau project from the UN Comtrade downloads.

Run on your own computer. No extra packages are needed:

    cd "C:\\Users\\Joan Casaramona\\Documents\\Ships\\tableau-shipping-geospatial\\data\\raw"
    python ..\\..\\prep\\03_build_tradelanes.py

Reads   data/raw/comtrade/hs<code>_<year>.csv           exports, as reported by the exporter
        data/raw/comtrade/hs<code>_<year>_imports.csv   imports, as reported by the buyer (optional)
Writes  data/out/tradelanes.csv           one row per commodity, year, exporter and importer
        data/out/tradelanes_qa.csv        one row per commodity, year and exporter: which source was used and why
        data/out/tradelanes_manifest.json inputs, rules and counts, so the run can be reproduced

Rules, in order:
 1. Rows whose partner is "World" are totals and never become lanes.
 2. An exporter's own report is used when at least 3 named partner countries cover at least
    half of its export value. Some exporters (Saudi Arabia, Iraq, Kuwait, Oman) report their
    whole total under the catch-all partner "Areas, nes" and fail this test.
 3. For those exporters, and for exporters that do not appear in the export files at all
    (UAE, Iran, Russia), the buyers' import reports are used instead, where the import
    files exist.
 4. Comtrade code 490 "Other Asia, nes" is how Comtrade reports Taiwan. It is mapped to
    Taiwan and flagged.
 5. Weight is missing or implausible in some rows. When the value per tonne is more than 5
    times above or below the median for that commodity and year, and also more than 5 times
    away from the reporting country's own median, or the weight is missing,
    the weight is estimated from the value and the row is flagged. Both the reported and
    the used weight stay in the output. A lane more than 1.2 times larger than the importer's
    own reported total imports is also re-estimated from value and flagged.
 6. Russian wheat and maize lanes from 2022 are scaled to the USDA PSD total when
    data/out/russia_lanes_scaled.csv exists (run 04_russia_estimates.py first). The
    destination mix still comes from buyers' reports.

Source: UN Comtrade (comtradeplus.un.org). Flows are country to country, all transport modes.
They are not port to port and not seaborne only.
"""
import csv
import json
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "comtrade"
OUT = ROOT / "data" / "out"

COMMODITIES = {
    "2709": "crude oil",
    "2710": "refined petroleum products",
    "1001": "wheat",
    "1005": "maize",
    "2601": "iron ore",
    "2701": "coal",
    "1201": "soybeans",
    "2606": "bauxite",
}
YEARS = range(2018, 2025)

WORLD = "0"
TAIWAN_CODE = "490"
MIN_COVERAGE = 0.5
MIN_NAMED_PARTNERS = 3
PRICE_BAND = 5.0
REPORTER_TRUST_BAND = 20.0  # a reporter's own median further than this from the global median is ignored
MIN_VALUE_USD = 1_000_000

# Cross-check against EIA (Today in Energy, 2025-06, "Amid regional conflict, the Strait of
# Hormuz remains critical oil chokepoint"): 2024 Hormuz flow 20 million b/d of crude,
# condensate and products; Saudi Arabia 5.5 million b/d, which is 38% of Hormuz crude and
# condensate; China, India, Japan and South Korea together 69% of Hormuz crude and condensate.
RUSSIA_SCALED_HS = ("1001", "1005")
GULF_INSIDE_HORMUZ =("SAU", "IRQ", "KWT", "ARE", "QAT", "BHR")
BBL_PER_TONNE = 7.33  # common approximation for crude, varies by grade
EIA_SAUDI_MBD = 5.5
EIA_SAUDI_SHARE = 0.38
EIA_FOUR_ASIA_SHARE = 0.69


def num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def load(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def party(row, side):
    """Return (iso3, name, mapped) for the reporter or the partner of a row.

    iso3 is empty when the party is not a single country (World, Areas nes and similar).
    """
    code = row[side + "Code"]
    name = row[side + "Desc"]
    if code == TAIWAN_CODE:
        return "TWN", "Taiwan (reported as Other Asia, nes)", True
    iso = row[side + "ISO"].strip()
    # Catch-all partners such as E19 "Other Europe, nes" carry digits in their code
    if code == WORLD or len(iso) != 3 or iso.startswith("_") or any(ch.isdigit() for ch in iso):
        return "", name, False
    return iso, name, False


def row_price(r):
    value = num(r["primaryValue"])
    tonnes = num(r["netWgt"]) / 1000.0
    if r["partnerCode"] != WORLD and value >= MIN_VALUE_USD and tonnes >= 1000:
        return value / tonnes
    return None


def median_price(rows):
    """Median USD per tonne over bilateral rows that have a usable weight and value."""
    prices = [p for p in map(row_price, rows) if p]
    return statistics.median(prices) if prices else None


def reporter_medians(rows, global_price=None):
    """Median USD per tonne per reporting country, where it has at least 3 usable rows.

    Some countries consistently report low or high unit values (Australian bauxite, for
    example). A row is only treated as an outlier when it is far from both the global median
    and its own reporter's median, so a whole country is not rewritten by the global rule.
    A reporter whose own median is itself more than 20 times away from the global median is
    not trusted (Mozambique's import records price fuel at about 1 USD a tonne). The wider
    band keeps genuinely cheap exporters, such as Australian bauxite at about 39 USD a tonne
    against a global median of 214 that includes high-value calcined bauxite.
    """
    by_rep = defaultdict(list)
    for r in rows:
        p = row_price(r)
        if p:
            by_rep[r["reporterCode"]].append(p)
    out = {}
    for k, v in by_rep.items():
        if len(v) < 3:
            continue
        m = statistics.median(v)
        if global_price and not (1 / REPORTER_TRUST_BAND <= m / global_price <= REPORTER_TRUST_BAND):
            continue
        out[k] = m
    return out


def add_lane(lanes, key, names, row, source, price, flags, rep_price=None, importer_cap_mt=None):
    value = num(row["primaryValue"])
    kg = num(row["netWgt"])
    reported_mt = kg / 1e9
    used_mt = reported_mt
    flag = set(flags)
    if price and value >= MIN_VALUE_USD:
        if kg <= 0:
            used_mt = value / price / 1e6
            flag.add("weight_from_value")
        else:
            unit = value / (kg / 1000.0)
            off_global = not (1 / PRICE_BAND <= unit / price <= PRICE_BAND)
            off_own = rep_price is None or not (1 / PRICE_BAND <= unit / rep_price <= PRICE_BAND)
            if off_global and off_own:
                used_mt = value / price / 1e6
                flag.add("price_outlier_weight_from_value")
    if (importer_cap_mt and price and value > 0 and used_mt > 1.2 * importer_cap_mt
            and "price_outlier_weight_from_value" not in flag):
        # A single lane cannot be larger than everything the importer says it imported
        used_mt = value / price / 1e6
        flag.add("exceeds_importer_total_weight_from_value")
    if used_mt <= 0:
        return
    lane = lanes.setdefault(
        key,
        {"exporter": names[0], "importer": names[1], "used": 0.0, "reported": 0.0,
         "value": 0.0, "flags": set(), "source": source},
    )
    lane["used"] += used_mt
    lane["reported"] += reported_mt
    lane["value"] += value
    lane["flags"] |= flag


def build(code, year, lanes, qa):
    exp_path = RAW / ("hs%s_%d.csv" % (code, year))
    imp_path = RAW / ("hs%s_%d_imports.csv" % (code, year))
    exp_rows = load(exp_path) if exp_path.exists() else []
    imp_rows = load(imp_path) if imp_path.exists() else []
    if not exp_rows and not imp_rows:
        return
    price = median_price(exp_rows + imp_rows)
    rep_exp = reporter_medians(exp_rows, price)
    rep_imp = reporter_medians(imp_rows, price)
    importer_total = {}
    for r in imp_rows:
        if r["partnerCode"] == WORLD and r["reporterISO"]:
            importer_total[r["reporterISO"].strip()] = num(r["netWgt"]) / 1e9

    world_value, world_kg = {}, {}
    named_rows = defaultdict(list)
    names = {}
    for r in exp_rows:
        e_iso, e_name, _ = party(r, "reporter")
        if not e_iso:
            continue
        names[e_iso] = e_name
        if r["partnerCode"] == WORLD:
            world_value[e_iso] = num(r["primaryValue"])
            world_kg[e_iso] = num(r["netWgt"])
        elif party(r, "partner")[0]:
            named_rows[e_iso].append(r)

    mirror = defaultdict(list)
    for r in imp_rows:
        if r["partnerCode"] == WORLD:
            continue
        e_iso, e_name, _ = party(r, "partner")
        i_iso, _, _ = party(r, "reporter")
        if e_iso and i_iso and e_iso != i_iso:
            names.setdefault(e_iso, e_name)
            mirror[e_iso].append(r)

    decisions = {}
    for e_iso in sorted(set(world_value) | set(mirror)):
        rows_named = named_rows.get(e_iso, [])
        wv = world_value.get(e_iso, 0.0)
        named_value = sum(num(r["primaryValue"]) for r in rows_named)
        coverage = (named_value / wv) if wv else None
        partners = len({party(r, "partner")[0] for r in rows_named})
        own_ok = (
            partners >= MIN_NAMED_PARTNERS
            and (coverage is None or coverage >= MIN_COVERAGE)
        )
        if own_ok:
            source, rows, side_e, side_i = "exporter_reported", rows_named, "reporter", "partner"
        elif mirror.get(e_iso):
            source, rows, side_e, side_i = "importer_reported", mirror[e_iso], "partner", "reporter"
        else:
            source, rows = None, []
        decisions[e_iso] = (source, coverage, partners, wv, world_kg.get(e_iso))
        for r in rows:
            a_iso, a_name, a_map = party(r, side_e)
            b_iso, b_name, b_map = party(r, side_i)
            flags = {"taiwan_from_other_asia_nes"} if (a_map or b_map) else set()
            reps = rep_exp if source == "exporter_reported" else rep_imp
            add_lane(lanes, (code, year, a_iso, b_iso), (a_name, b_name), r, source, price, flags,
                     reps.get(r["reporterCode"]), importer_total.get(b_iso))

    totals, counts = defaultdict(float), defaultdict(int)
    for k, lane in lanes.items():
        if k[0] == code and k[1] == year:
            totals[k[2]] += lane["used"]
            counts[k[2]] += 1
    for e_iso, (source, coverage, partners, wv, wkg) in decisions.items():
        in_export_file = e_iso in world_value
        if source is None:
            note = "no destination detail: only catch-all partners and no buyer reports available"
        elif source == "importer_reported" and in_export_file:
            note = "exporter reported only catch-all or too few partners; buyer reports used"
        elif source == "importer_reported":
            note = "exporter not in the export file; buyer reports used"
        else:
            note = ""
        world_mt = (wkg / 1e9) if wkg else None
        ratio = (totals[e_iso] / world_mt) if world_mt else None
        qa.append({
            "commodity_hs": code,
            "commodity": COMMODITIES[code],
            "year": year,
            "exporter_iso3": e_iso,
            "exporter": names.get(e_iso, ""),
            "source_used": source or "none",
            "world_total_mt_reported": "" if world_mt is None else round(world_mt, 3),
            "world_value_usd": round(wv),
            "named_partner_value_coverage": "" if coverage is None else round(coverage, 3),
            "named_partners": partners,
            "lanes_mt_used": round(totals[e_iso], 3),
            "lanes_count": counts[e_iso],
            "lanes_vs_world_total": "" if ratio is None else round(ratio, 3),
            "note": note,
        })


def apply_russia_scaling(lanes):
    """Replace Russian wheat and maize lanes from 2022 with the PSD-scaled weights.

    Russia stopped reporting to Comtrade in 2022 and buyers' reports cover only part of its
    grain exports. data/out/russia_lanes_scaled.csv (from 04_russia_estimates.py) keeps the
    buyers' destination mix and scales it to the USDA PSD total. The buyer-reported weight
    stays in weight_mt_reported. Coal and crude are left as reported by buyers, because
    buyers' reports matched Russia's own figures closely in 2018 to 2021.
    """
    path = OUT / "russia_lanes_scaled.csv"
    if not path.exists():
        print("No %s; Russian grain lanes stay as reported by buyers." % path.name)
        print("Run prep/04_russia_estimates.py first to scale them to the USDA total.")
        return 0
    count = 0
    for r in load(path):
        if r["commodity_hs"] not in RUSSIA_SCALED_HS:
            continue
        key = (r["commodity_hs"], int(r["year"]), "RUS", r["importer_iso3"])
        lane = lanes.get(key)
        if lane is None or lane["source"] != "importer_reported":
            continue
        lane["used"] = float(r["scaled_to_psd_mt"])
        lane["source"] = "importer_reported_scaled_to_usda"
        lane["flags"].add("scaled_to_usda_psd_total")
        count += 1
    return count


def write_csv(path, fieldnames, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def hormuz_check(lanes, year=2024):
    by_exporter = defaultdict(float)
    to_four = total = 0.0
    for (code, y, e_iso, i_iso), lane in lanes.items():
        if code == "2709" and y == year and e_iso in GULF_INSIDE_HORMUZ:
            by_exporter[e_iso] += lane["used"]
            total += lane["used"]
            if i_iso in ("CHN", "IND", "JPN", "KOR"):
                to_four += lane["used"]
    days = 366 if year % 4 == 0 else 365

    def mbd(mt):
        return mt * BBL_PER_TONNE / days

    eia_crude = EIA_SAUDI_MBD / EIA_SAUDI_SHARE
    result = {
        "year": year,
        "gulf_exporters_crude_mt": round(total, 1),
        "gulf_exporters_crude_mbd": round(mbd(total), 2),
        "by_exporter_mbd": {k: round(mbd(v), 2) for k, v in sorted(by_exporter.items())},
        "saudi_mbd_comtrade": round(mbd(by_exporter.get("SAU", 0.0)), 2),
        "saudi_mbd_eia_through_hormuz": EIA_SAUDI_MBD,
        "eia_hormuz_crude_condensate_mbd_derived": round(eia_crude, 1),
        "share_to_china_india_japan_korea": round(to_four / total, 3) if total else None,
        "eia_share_to_china_india_japan_korea": EIA_FOUR_ASIA_SHARE,
    }
    print()
    print("Hormuz cross-check, crude oil, %d" % year)
    print("  Gulf exporters in Comtrade (%s): %.1f Mt, %.1f million b/d"
          % (", ".join(GULF_INSIDE_HORMUZ), total, mbd(total)))
    for k, v in sorted(by_exporter.items(), key=lambda kv: -kv[1]):
        print("    %s  %.1f Mt  %.2f million b/d" % (k, v, mbd(v)))
    print("  EIA: Saudi Arabia %.1f million b/d through Hormuz; Hormuz crude and condensate about"
          " %.1f million b/d (5.5 / 38%%)" % (EIA_SAUDI_MBD, eia_crude))
    if total:
        print("  Share of Gulf crude going to China, India, Japan and Korea: %.0f%% (EIA, Hormuz flows: %.0f%%)"
              % (100 * to_four / total, 100 * EIA_FOUR_ASIA_SHARE))
    print("  This is a size check, not a like-for-like test. The Comtrade total includes oil that")
    print("  leaves outside Hormuz by pipeline (Yanbu, Fujairah) and leaves out Iran.")
    return result


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    lanes, qa = {}, []
    no_imports = []
    for code in COMMODITIES:
        for year in YEARS:
            build(code, year, lanes, qa)
        if not any((RAW / ("hs%s_%d_imports.csv" % (code, y))).exists() for y in YEARS):
            no_imports.append(code)

    scaled_used = apply_russia_scaling(lanes)

    rows = []
    for (code, year, e_iso, i_iso), lane in lanes.items():
        tonnes = lane["reported"] * 1e6
        rows.append({
            "commodity_hs": code,
            "commodity": COMMODITIES[code],
            "year": year,
            "exporter_iso3": e_iso,
            "exporter": lane["exporter"],
            "importer_iso3": i_iso,
            "importer": lane["importer"],
            "weight_mt_used": round(lane["used"], 4),
            "weight_mt_reported": round(lane["reported"], 4),
            "value_usd": round(lane["value"]),
            "usd_per_tonne_reported": round(lane["value"] / tonnes) if tonnes > 0 else "",
            "source": lane["source"],
            "flag": ";".join(sorted(lane["flags"])),
        })
    rows.sort(key=lambda r: (r["commodity_hs"], r["year"], -r["weight_mt_used"]))
    fields = ["commodity_hs", "commodity", "year", "exporter_iso3", "exporter", "importer_iso3",
              "importer", "weight_mt_used", "weight_mt_reported", "value_usd",
              "usd_per_tonne_reported", "source", "flag"]
    write_csv(OUT / "tradelanes.csv", fields, rows)
    qa.sort(key=lambda r: (r["commodity_hs"], r["year"], -r["world_value_usd"]))
    write_csv(OUT / "tradelanes_qa.csv", list(qa[0].keys()), qa)

    flag_counts = defaultdict(int)
    for r in rows:
        for f in filter(None, r["flag"].split(";")):
            flag_counts[f] += 1
    source_counts = defaultdict(int)
    for r in rows:
        source_counts[r["source"]] += 1
    print("Wrote %d lanes to %s" % (len(rows), OUT / "tradelanes.csv"))
    print("Lanes by source:", dict(source_counts))
    print("Flags:", dict(flag_counts))
    print("Russian grain lanes scaled to the USDA total:", scaled_used)
    if no_imports:
        print()
        print("No buyer-reported (import) files found for HS %s." % ", ".join(no_imports))
        print("Exporters that do not report to Comtrade (for example Russia for wheat and coal)")
        print("are missing from those commodities until the import files are downloaded:")
        print("    python ..\\..\\prep\\02_download_comtrade.py M %s" % ",".join(no_imports))
    check = hormuz_check(lanes)

    manifest = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "script": "prep/03_build_tradelanes.py",
        "years": [min(YEARS), max(YEARS)],
        "commodities": COMMODITIES,
        "rules": {
            "min_named_partners": MIN_NAMED_PARTNERS,
            "min_value_coverage": MIN_COVERAGE,
            "price_outlier_band": PRICE_BAND,
            "min_value_for_price_checks_usd": MIN_VALUE_USD,
        },
        "input_files": sorted(p.name for p in RAW.glob("*.csv")),
        "lane_rows": len(rows),
        "lanes_by_source": dict(source_counts),
        "flag_counts": dict(flag_counts),
        "russia_grain_lanes_scaled_to_usda": scaled_used,
        "commodities_without_import_files": no_imports,
        "hormuz_check": check,
    }
    with open(OUT / "tradelanes_manifest.json", "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)


if __name__ == "__main__":
    main()
