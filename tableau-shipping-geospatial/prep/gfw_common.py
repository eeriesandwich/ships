"""Shared settings and request code for the Global Fishing Watch scripts (11 and 12).

Licence: GFW API terms, CC BY-NC 4.0 (non-commercial only); the dataset readme
also names CC BY-SA 4.0. Follow both: attribute, non-commercial, same licence
on derived tables. Attribution line for anything published:
"Powered by Global Fishing Watch." linked to https://globalfishingwatch.org

The token is read from the environment variable GFW_TOKEN and never written
to any file.
"""
import io
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

ENDPOINT = "https://gateway.api.globalfishingwatch.org/v3/4wings/report"
DATASET = "public-global-presence:latest"

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "gfw"
OUT = ROOT / "data" / "out"

FIRST_MONTH, LAST_MONTH = "2023-06", "2026-11"

# Lens boxes for the heat maps: (lon_min, lat_min, lon_max, lat_max)
REGIONS = {
    "hormuz":            (54.5, 24.0, 58.5, 27.5),
    "bab_el_mandeb":     (41.5, 11.0, 46.0, 15.5),
    "suez":              (31.8, 29.3, 33.2, 31.6),
    "panama":            (-80.3, 8.5, -79.2, 9.6),
    "turkish_straits":   (26.0, 40.0, 29.6, 41.6),
    "malacca":           (101.0, 0.8, 104.6, 3.0),
    "cape_of_good_hope": (17.0, -37.0, 23.0, -33.5),
}

# Gates for counting ships: narrow strips laid across the shipping lane,
# about 0.3 degrees wide so a ship at 15 knots leaves at least one hourly
# position inside. Ships at anchor are dropped with the speed filter.
GATES = {
    "hormuz":            (56.35, 26.20, 56.65, 26.80),   # narrows off Musandam, lanes run east-west
    "bab_el_mandeb":     (43.15, 12.45, 43.55, 12.75),   # the strait itself, lanes run north-south
    "suez":              (32.25, 30.70, 32.40, 30.95),   # canal north of Ismailia, no anchorage
    "panama":            (-79.70, 9.02, -79.62, 9.10),   # Culebra Cut, no anchorage
    "turkish_straits":   (28.98, 41.00, 29.12, 41.25),   # Bosporus (local ferries split out by type)
    "malacca":           (102.55, 1.20, 102.85, 2.30),   # strait off Malacca town, lanes run NW-SE
    "cape_of_good_hope": (19.85, -37.00, 20.15, -34.85), # line south from Cape Agulhas
}

# Baseline months per choke point for the per-cell change. Each window is a
# calm period inside the download range: before the Red Sea attacks for the
# Red Sea group, after the 2023-24 drought limits for Panama, before the
# February 2026 war for Hormuz.
BASELINE = {
    "hormuz":            ("2025-02", "2026-01"),
    "bab_el_mandeb":     ("2023-06", "2023-10"),
    "suez":              ("2023-06", "2023-10"),
    "cape_of_good_hope": ("2023-06", "2023-10"),
    "panama":            ("2025-01", "2025-12"),
    "turkish_straits":   ("2025-01", "2025-12"),
    "malacca":           ("2025-01", "2025-12"),
}

MOVING = "speed in ('2-4','4-6','6-10','10-15','15-25','>25')"

HEADERS_BASE = {
    "Content-Type": "application/json",
    "Content-Language": "en-EN",
    # Cloudflare in front of the API rejects Python's default
    # User-Agent with "error code: 1010", so send a named one.
    "User-Agent": "shipping-chokepoints-portfolio/1.0 (python)",
    "Accept": "*/*",
}


def token():
    t = os.environ.get("GFW_TOKEN", "").strip()
    if not t:
        sys.exit("GFW_TOKEN is not set. Open a new Git Bash window after running setx.")
    return t


def months(first=FIRST_MONTH, last=LAST_MONTH):
    out, y, m = [], int(first[:4]), int(first[5:])
    while f"{y:04d}-{m:02d}" <= last:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def add_months(ym, n):
    y, m = int(ym[:4]), int(ym[5:]) - 1 + n
    return f"{y + m // 12:04d}-{m % 12 + 1:02d}"


def body(bbox):
    # The docs show the geojson as a string; the live API wants an object.
    x0, y0, x1, y1 = bbox
    polygon = {"type": "Polygon",
               "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}
    fc = {"type": "FeatureCollection",
          "features": [{"type": "Feature", "properties": {}, "geometry": polygon}]}
    return json.dumps({"geojson": fc}).encode()


def report(tok, bbox, params):
    """POST one report and return the zip bytes. Retries when the server is busy."""
    url = ENDPOINT + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=body(bbox), method="POST",
                                 headers=dict(HEADERS_BASE, Authorization=f"Bearer {tok}"))
    for attempt in range(8):
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            text = e.read().decode(errors="replace")[:500]
            if e.code in (429, 500, 502, 503, 524) and attempt < 7:
                wait = 30 * (attempt + 1)
                print(f"    HTTP {e.code}, waiting {wait}s and retrying")
                time.sleep(wait)
                continue
            raise RuntimeError(f"HTTP {e.code}: {text}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < 7:
                print(f"    {e}, retrying in 30s")
                time.sleep(30)
                continue
            raise


def read_zip(blob):
    """Return the CSV inside a report zip with snake_case column names."""
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".csv")]
        if not names:
            raise RuntimeError(f"No CSV in the zip: {z.namelist()}")
        df = pd.concat([pd.read_csv(z.open(n)) for n in names], ignore_index=True)
    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
    return df.rename(columns={"vessel_presence_hours": "hours", "vessel_ids": "vessels"})
