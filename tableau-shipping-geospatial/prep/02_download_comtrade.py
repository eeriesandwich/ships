"""Download UN Comtrade annual export data for the project commodities.

Run on your own computer. Needs Python 3.8+ and no extra packages.

The subscription key is read from the environment variable COMTRADE_KEY so it
never sits in a file. In PowerShell, for the current window only:

    $env:COMTRADE_KEY = "paste-your-primary-key-here"
    cd "C:\\Users\\Joan Casaramona\\Documents\\Ships\\tableau-shipping-geospatial\\data\\raw"
    python ..\\..\\prep\\02_download_comtrade.py

One file per commodity and year goes to the subfolder comtrade/, for example
comtrade/hs2709_2024.csv. Existing files are skipped, so the script can be
re-run after an interruption without using up the daily call allowance.

Budget: 8 commodities x 7 years = 56 calls, against a free allowance of 500
calls per day with up to 100,000 records per call.

This script has not been run by Claude. The endpoint and parameter names follow
the public Comtrade API documentation as understood; if the service rejects a
parameter, the error text is printed and the script stops.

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
YEARS = range(2018, 2025)  # 2018 to 2024; 2025 is often incomplete, add it later
OUT_DIR = "comtrade"
PAUSE_SECONDS = 2  # the free tier allows about one call per second


def fetch(code, year, key, flow):
    params = {
        "cmdCode": code,
        "period": str(year),
        "flowCode": flow,      # X = exports (importer is the partner), M = imports (exporter is the partner)
        "motCode": "0",        # all transport modes
        "customsCode": "C00",  # total customs procedures
        "partner2Code": "0",   # no second-partner breakdown
        "includeDesc": "true",
    }
    req = urllib.request.Request(
        URL + "?" + urllib.parse.urlencode(params),
        headers={"Ocp-Apim-Subscription-Key": key, "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.load(resp)


def main():
    key = os.environ.get("COMTRADE_KEY", "").strip()
    if not key:
        sys.exit("Set the COMTRADE_KEY environment variable first (see the top of this file).")
    os.makedirs(OUT_DIR, exist_ok=True)

    # Usage:  python 02_download_comtrade.py            -> exports, all commodities
    #         python 02_download_comtrade.py M 2709,2710 -> imports, crude and refined only
    # Imports are the mirror view: they fill in exporters that report no partner
    # breakdown (Saudi Arabia, Iraq, Kuwait) or do not report at all (UAE, Iran).
    flow = sys.argv[1].upper() if len(sys.argv) > 1 else "X"
    if flow not in ("X", "M"):
        sys.exit("First argument must be X or M.")
    wanted = sys.argv[2].split(",") if len(sys.argv) > 2 else list(COMMODITIES)
    suffix = "" if flow == "X" else "_imports"

    for code in wanted:
        label = COMMODITIES[code]
        for year in YEARS:
            path = os.path.join(OUT_DIR, "hs%s_%d%s.csv" % (code, year, suffix))
            if os.path.exists(path):
                print("skip", path)
                continue
            try:
                data = fetch(code, year, key, flow)
            except urllib.error.HTTPError as err:
                body = err.read().decode("utf-8", "replace")[:500]
                sys.exit("HTTP %s for HS %s %d: %s" % (err.code, code, year, body))
            rows = data.get("data") or []
            if not rows:
                print("no rows for HS %s (%s) %d: %s" % (code, label, year, str(data)[:300]))
                continue
            fields = sorted({k for r in rows for k in r})
            with open(path, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
            print("wrote %d rows to %s" % (len(rows), path))
            if len(rows) >= 100000:
                print("  warning: hit the 100,000 record cap, split this query by reporter")
            time.sleep(PAUSE_SECONDS)


if __name__ == "__main__":
    main()
