"""Download IMF PortWatch daily chokepoint transit data for the Tableau project.

Run this on your own computer (the Claude workspace cannot reach the data host).
Needs Python 3.8+ and no extra packages. No account or key is required.

    python 01_download_portwatch.py

Writes two files next to the script:
    chokepoints_all.csv   every chokepoint PortWatch lists (id, name, location)
    portwatch_daily.csv   daily transits and capacity for the six project chokepoints

This script has not been run by Claude: the workspace proxy blocked the host.
If a field name or layer number differs from what is assumed below, the error
message or the printed chokepoint list will show it.

Source: UN Global Platform; IMF PortWatch (portwatch.imf.org).
"""
import csv
import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services"
DAILY_URL = BASE + "/Daily_Chokepoints_Data/FeatureServer/0/query"
LIST_URL = BASE + "/PortWatch_chokepoints_database/FeatureServer/0/query"
PAGE = 1000  # the service returns at most 1000 records per call

# Match on name so the script does not depend on remembered ids.
WANTED = {
    "hormuz": "Strait of Hormuz",
    "bab": "Bab el-Mandeb",
    "suez": "Suez Canal",
    "cape of good hope": "Cape of Good Hope",
    "panama": "Panama Canal",
    "bosp": "Turkish Straits (Bosporus)",
    "malacca": "Malacca Strait",
}


def call(url, params):
    query = urllib.parse.urlencode(params)
    with urllib.request.urlopen(url + "?" + query, timeout=60) as resp:
        data = json.load(resp)
    if "error" in data:
        raise RuntimeError(data["error"])
    return data


def fetch_all(url, where):
    rows, offset = [], 0
    while True:
        data = call(url, {
            "where": where,
            "outFields": "*",
            "f": "json",
            "orderByFields": "ObjectId",
            "resultOffset": offset,
            "resultRecordCount": PAGE,
        })
        feats = data.get("features", [])
        rows.extend(f["attributes"] for f in feats)
        if len(feats) < PAGE:
            return rows
        offset += PAGE
        time.sleep(0.5)


def write_csv(path, rows):
    if not rows:
        print("No rows for", path)
        return
    fields = sorted({k for r in rows for k in r})
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print("Wrote", len(rows), "rows to", path)


def main():
    chokepoints = fetch_all(LIST_URL, "1=1")
    write_csv("chokepoints_all.csv", chokepoints)

    picked = {}
    for row in chokepoints:
        name = str(row.get("portname", "")).lower()
        for key, label in WANTED.items():
            if key in name:
                picked[row["portid"]] = label
    print("Matched chokepoints:")
    for pid, label in sorted(picked.items()):
        print("  ", pid, "->", label)
    missing = set(WANTED.values()) - set(picked.values())
    if missing:
        print("Not matched (check chokepoints_all.csv):", ", ".join(sorted(missing)))
    if not picked:
        return

    ids = ",".join("'%s'" % pid for pid in picked)
    daily = fetch_all(DAILY_URL, "portid IN (%s)" % ids)
    for row in daily:
        ms = row.get("date")
        if isinstance(ms, (int, float)):
            row["date"] = datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        row["project_label"] = picked.get(row.get("portid"), "")
    write_csv("portwatch_daily.csv", daily)


if __name__ == "__main__":
    main()
