"""Test how well UN Comtrade splits trade by transport mode (sea, rail, road, pipeline).

Downloads one year (2023) of buyer-reported imports for the six project commodities with
no transport-mode filter, so every mode a country reports comes back as its own row.
That is 6 calls against the free allowance of 500 per day.

Run on your own computer. The key is read from COMTRADE_KEY, as in 02_download_comtrade.py:

    $env:COMTRADE_KEY = "your-key"
    cd "C:\\Users\\Joan Casaramona\\Documents\\Ships\\tableau-shipping-geospatial\\data\\raw"
    python ..\\..\\prep\\05_download_comtrade_modes.py

Writes comtrade_modes/hs<code>_2023_imports_modes.csv and prints, per commodity, the modes
found and how much of the import tonnage carries a mode breakdown. Existing files are skipped.

Source: UN Comtrade (comtradeplus.un.org).
"""
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict

URL = "https://comtradeapi.un.org/data/v1/get/C/A/HS"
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
YEAR = 2023
OUT_DIR = "comtrade_modes"
PAUSE_SECONDS = 2


def fetch(code, key, flow):
    params = {
        "cmdCode": code,
        "period": str(YEAR),
        "flowCode": flow,
        "customsCode": "C00",
        "partner2Code": "0",
        "includeDesc": "true",
        # motCode left out on purpose: all transport modes come back as separate rows
    }
    req = urllib.request.Request(
        URL + "?" + urllib.parse.urlencode(params),
        headers={"Ocp-Apim-Subscription-Key": key, "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        return json.load(resp)


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def summarise(path, label):
    with open(path, newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r.get("partnerCode") != "0"]
    by_mode = defaultdict(float)
    total_by_reporter = defaultdict(float)
    split_by_reporter = defaultdict(float)
    for r in rows:
        mt = num(r.get("netWgt")) / 1e9
        mode = "%s %s" % (r.get("motCode", ""), r.get("motDesc", ""))
        by_mode[mode] += mt
        if r.get("motCode") == "0":
            total_by_reporter[r["reporterISO"]] += mt
        else:
            split_by_reporter[r["reporterISO"]] += mt
    total = sum(total_by_reporter.values())
    covered = sum(total_by_reporter[k] for k in total_by_reporter if split_by_reporter.get(k, 0) > 0)
    print()
    print("%s (%s), %d: %d reporters, %.0f Mt in the total-mode rows"
          % (label, path, YEAR, len(total_by_reporter), total))
    for mode, mt in sorted(by_mode.items(), key=lambda kv: -kv[1]):
        print("   %-40s %8.1f Mt" % (mode, mt))
    if total:
        print("   Share of tonnage from reporters that give any mode split: %.0f%%" % (100 * covered / total))


def main():
    key = os.environ.get("COMTRADE_KEY", "").strip()
    if not key:
        sys.exit("Set the COMTRADE_KEY environment variable first (see the top of this file).")
    os.makedirs(OUT_DIR, exist_ok=True)
    # Usage:  python 05_download_comtrade_modes.py           -> imports, all six commodities
    #         python 05_download_comtrade_modes.py X 2710    -> exports as reported by the exporter
    flow = sys.argv[1].upper() if len(sys.argv) > 1 else "M"
    if flow not in ("X", "M"):
        sys.exit("First argument must be X or M.")
    wanted = sys.argv[2].split(",") if len(sys.argv) > 2 else list(COMMODITIES)
    kind = "imports" if flow == "M" else "exports"
    for code in wanted:
        label = COMMODITIES[code]
        path = os.path.join(OUT_DIR, "hs%s_%d_%s_modes.csv" % (code, YEAR, kind))
        if not os.path.exists(path):
            try:
                data = fetch(code, key, flow)
            except urllib.error.HTTPError as err:
                body = err.read().decode("utf-8", "replace")[:500]
                sys.exit("HTTP %s for HS %s: %s" % (err.code, code, body))
            rows = data.get("data") or []
            if not rows:
                print("no rows for HS %s: %s" % (code, str(data)[:300]))
                continue
            fields = sorted({k for r in rows for k in r})
            with open(path, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
            print("wrote %d rows to %s" % (len(rows), path))
            if len(rows) >= 100000:
                print("  warning: hit the 100,000 record cap; this commodity needs splitting by reporter")
            time.sleep(PAUSE_SECONDS)
        summarise(path, label)


if __name__ == "__main__":
    main()
