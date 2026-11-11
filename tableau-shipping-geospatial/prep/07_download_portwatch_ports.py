"""Download the IMF PortWatch ports database (about 1,400 ports with coordinates and vessel counts).

Used to place each trade lane at a real port instead of a country centre: for every country
the script that follows picks the port with the most tanker calls (crude and products) or
the most dry bulk calls (iron ore, coal, grains, soybeans, bauxite).

Run on your own computer, from the project folder:
    cd "C:\\Users\\Joan Casaramona\\Documents\\Ships\\tableau-shipping-geospatial\\data\\raw"
    python ..\\..\\prep\\07_download_portwatch_ports.py

Writes data/raw/portwatch_ports.csv. No key needed.

The service name is assumed to follow the chokepoint service (PortWatch_chokepoints_database).
If the call fails, the error is printed; the PortWatch "Access the Data" page lists the URL.

Source: UN Global Platform; IMF PortWatch (portwatch.imf.org).
"""
import csv
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services"
CANDIDATES = ["PortWatch_ports_database", "Ports_database", "PortWatch_ports"]
PAGE = 1000
OUT = "portwatch_ports.csv"


def call(url, params):
    with urllib.request.urlopen(url + "?" + urllib.parse.urlencode(params), timeout=60) as resp:
        data = json.load(resp)
    if "error" in data:
        raise RuntimeError(data["error"])
    return data


def fetch_all(url):
    rows, offset = [], 0
    while True:
        data = call(url, {"where": "1=1", "outFields": "*", "f": "json",
                          "orderByFields": "ObjectId", "resultOffset": offset,
                          "resultRecordCount": PAGE})
        feats = data.get("features", [])
        rows.extend(f["attributes"] for f in feats)
        if len(feats) < PAGE:
            return rows
        offset += PAGE
        time.sleep(0.5)


def main():
    for name in CANDIDATES:
        url = "%s/%s/FeatureServer/0/query" % (BASE, name)
        try:
            rows = fetch_all(url)
        except (RuntimeError, urllib.error.HTTPError) as err:
            print("%s: %s" % (name, err))
            continue
        if not rows:
            print("%s: no rows" % name)
            continue
        fields = sorted({k for r in rows for k in r})
        with open(OUT, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        print("Wrote %d ports from %s to %s" % (len(rows), name, OUT))
        print("Fields:", ", ".join(fields))
        return
    sys.exit("No ports service found under the names tried. Check the PortWatch 'Access the Data' page.")


if __name__ == "__main__":
    main()
