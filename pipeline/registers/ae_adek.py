"""United Arab Emirates: Abu Dhabi schools from the emirate's OpenData map service."""
from __future__ import annotations

from collections import Counter, defaultdict
import json
import math
import re
import time
from urllib.parse import urlencode

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

BASE = "https://arcgis.sdi.abudhabi.ae/agspublish/rest/services/OpenData/ADSDI_OpenData/MapServer"
LAYERS = (208, 211, 212)
FIELDS = ("OBJECTID,SCH_ESIS_ID,SCH_ACADEMIC_YEAR,SCH_NAME_EN,SCH_NAME_AR,"
          "SCH_EDUCATION_TYPE_EN,SCH_GRADES_EN,SCH_CYCLE_EN,SCH_PLOT_ID,SCH_REGION_EN,REPORT_SNAPSHOT")
QUERY = urlencode(dict(where="1=1", outFields=FIELDS, outSR=4326, f="geojson"))
URLS = {layer: f"{BASE}/{layer}/query?{QUERY}" for layer in LAYERS}

META = {
    "source": "ae_adek",
    "country_iso3": "ARE",
    "name": "Abu Dhabi Public, Private and Charter Schools",
    "publisher": "Abu Dhabi Spatial Data Infrastructure (AD-SDI) and ADEK",
    "url": "https://sdi.gov.abudhabi/sdi/opendata.html",
    "download_urls": list(URLS.values()),
    "licence": "Abu Dhabi SDI Open Data Terms (attribution)",
    "licence_url": "https://sdi.gov.abudhabi/sdi/search.html?variable=apps",
    "reference_year": 2024,
    "coverage": "Abu Dhabi emirate only",
    "notes": ("AD-SDI education layers, January 2025 snapshot, largely 2024/25. Pre-primary-only rows are "
              "excluded. Some private curriculum streams have different prefixes on the same three-digit "
              "school code; they are collapsed when the plot also matches. Other shared plots are flagged, "
              "as some coordinates identify a precinct rather than an individual school."),
}

BBOX = (51.45, 55.98, 22.55, 25.10)


def fetch(refresh: bool) -> None:
    for layer, url in URLS.items():
        path = raw_dir(META) / f"ADSDI_{layer}_2025-01.geojson"
        if refresh or not path.exists():
            time.sleep(0.5)
        common.fetch(url, path, refresh=refresh, note=f"Abu Dhabi AD-SDI education layer {layer}")


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    sites = defaultdict(list)
    unclassified = Counter()
    lon_min, lon_max, lat_min, lat_max = BBOX
    for layer in LAYERS:
        path = raw_dir(META) / f"ADSDI_{layer}_2025-01.geojson"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["type"] == "FeatureCollection" and not data.get("exceededTransferLimit")
        for feature in data["features"]:
            attrs = feature["properties"]
            sid = str(attrs["SCH_ESIS_ID"] or f"{layer}:{feature['id']}")
            grades = {int(grade) for grade in re.findall(r"\bG(\d{2})\b", attrs["SCH_GRADES_EN"] or "")}
            if not grades:
                log.add(source, sid, "register_out_of_scope", str(attrs["SCH_GRADES_EN"]))
                continue
            geometry = feature["geometry"]
            lon, lat = geometry["coordinates"] if geometry else (math.nan, math.nan)
            if math.isfinite(lon) and math.isfinite(lat) and (lon, lat) != (0, 0):
                if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
                    log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                    continue
            raw_type = attrs["SCH_EDUCATION_TYPE_EN"]
            plot = attrs["SCH_PLOT_ID"] or ""
            name = (attrs["SCH_NAME_EN"] or attrs["SCH_NAME_AR"] or "").strip()
            year = attrs["SCH_ACADEMIC_YEAR"] or META["reference_year"]
            # Private stream codes such as 7060 and 9060 can describe the same campus.
            site = (plot, sid[-3:]) if raw_type == "Private" and plot.startswith("Plot_") and sid.isdecimal() else (sid,)
            sites[site].append((sid, name, lat, lon, grades, raw_type, year, plot))

    rows = []
    for entries in sites.values():
        entries.sort(key=lambda row: (-len(row[4]), row[0]))
        sid, name, lat, lon, _, raw_type, year, plot = entries[0]
        for duplicate, *_ in entries[1:]:
            log.add(source, duplicate, "register_collapsed_to_site", sid)
        grades = set().union(*(entry[4] for entry in entries))
        primary, secondary = min(grades) <= 5, max(grades) >= 6
        level = "multiple" if primary and secondary else "primary" if primary else "secondary"
        if raw_type not in crosswalk:
            unclassified[raw_type or "NULL"] += 1
        kind = crosswalk.get(raw_type, {"mgmt_type": "unknown", "group": "unknown"})
        rows.append((source, sid, META["country_iso3"], lat, lon, level, raw_type,
                     kind["mgmt_type"], year, name, kind["group"], plot))
    for raw_type, count in sorted(unclassified.items()):
        log.add(source, raw_type, "register_unmapped_management_value_flag", f"{count} schools")

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE,
                lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER,
                name VARCHAR, "group" VARCHAR, plot VARCHAR)
        """)
        assert rows, "Abu Dhabi school layers have no in-scope schools"
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        for sid, plot in con.execute("""
            SELECT source_id, plot FROM reg WHERE starts_with(plot, 'Plot_')
            QUALIFY count(*) OVER (PARTITION BY plot) > 1 ORDER BY source_id
        """).fetchall():
            log.add(source, sid, "register_shared_plot_flag", plot)
        return write_points(con, "reg", META, log)
