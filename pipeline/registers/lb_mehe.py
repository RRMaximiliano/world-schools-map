"""Lebanon: official MEHE public and private school points."""
from __future__ import annotations

from collections import Counter
import json
import math
import re
import time
from urllib.parse import urlencode

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

BASE = "https://mehegis.mehe.gov.lb/server/rest/services/Hosted"
FIELDS = {
    "PublicSchools": "fid,cerd,name,نوع",
    "Private_Schools": "fid,ecrdid,schoolname,schoolsect,نوع_الرخصة",
    "SchoolsMap": "objectid,cerd,name,department",
}
URLS = {
    layer: f"{BASE}/{layer}/FeatureServer/0/query?"
    + urlencode(dict(where="1=1", outFields=fields, outSR=4326, f="geojson"))
    for layer, fields in FIELDS.items()
}

META = {
    "source": "lb_mehe",
    "country_iso3": "LBN",
    "name": "PublicSchools and Private_Schools",
    "publisher": "Lebanon Ministry of Education and Higher Education",
    "url": f"{BASE}/",
    "download_urls": list(URLS.values()),
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "schools in the ministry's GIS layers",
    "notes": ("2026 MEHE point layers. The public department field is joined by CERD code from SchoolsMap. "
              "The private layer provides no grade span. Explicit kindergarten, support-centre and adult "
              "labels are screened out. The layers provide no current operating status."),
}

BBOX = (35.05, 36.65, 33.02, 34.72)
EARLY_YEARS = re.compile(
    r"^(?:(?:مدرسة|تجمع)\s+)?(?:صفوف\s+)?(?:(?:ال)?روضة|حضانة|دار الحضانة|رياض الأطفال)(?:\s|$)"
)
NON_SCHOOL = re.compile(r"(?:تعليم الكبار|محو الأمية|مركز الدعم|مركز تربوي)")
PRIMARY = re.compile(r"ابتدائي")
SECONDARY = re.compile(r"ثانوي|متوسطة|تكميلية")


def fetch(refresh: bool) -> None:
    for index, (layer, url) in enumerate(URLS.items()):
        if index:
            time.sleep(0.5)
        common.fetch(url, raw_dir(META) / f"{layer}.geojson", refresh=refresh, note=f"MEHE layer {layer}")


def _features(layer: str):
    path = raw_dir(META) / f"{layer}.geojson"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["type"] == "FeatureCollection" and not data.get("properties", {}).get("exceededTransferLimit")
    return data["features"]


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    department = {feature["properties"]["cerd"]: feature["properties"]["department"]
                  for feature in _features("SchoolsMap")}
    rows = []
    unmapped = Counter()
    lon_min, lon_max, lat_min, lat_max = BBOX
    for layer, id_key, name_key in (
        ("PublicSchools", "cerd", "name"), ("Private_Schools", "ecrdid", "schoolname")
    ):
        for feature in _features(layer):
            attrs = feature["properties"]
            name = (attrs[name_key] or "").strip()
            code = attrs[id_key]
            sid = str(code) if code else f"{layer}:{feature['id']}"
            teaches_grades = PRIMARY.search(name) or SECONDARY.search(name)
            if NON_SCHOOL.search(name) or (EARLY_YEARS.search(name) and not teaches_grades):
                log.add(source, sid, "register_out_of_scope", name)
                continue
            if not name:
                log.add(source, sid, "register_missing_school_name", layer)
                continue
            geometry = feature["geometry"]
            lon, lat = geometry["coordinates"] if geometry else (math.nan, math.nan)
            if math.isfinite(lon) and math.isfinite(lat) and (lon, lat) != (0, 0):
                if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
                    log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                    continue
            if SECONDARY.search(name) or department.get(code) == "الثانوى":
                level = "secondary"
            elif PRIMARY.search(name):
                level = "primary"
            else:
                # The primary department also contains intermediate and combined schools.
                level = "unknown"
            sector = "PublicSchools" if layer == "PublicSchools" else attrs["schoolsect"]
            if sector not in crosswalk:
                unmapped[sector or "NULL"] += 1
            kind = crosswalk.get(sector, {"mgmt_type": "unknown", "group": "unknown"})
            rows.append((source, sid, META["country_iso3"], lat, lon, level, sector,
                         kind["mgmt_type"], META["reference_year"], name, kind["group"]))
    for sector, count in sorted(unmapped.items()):
        log.add(source, sector, "register_unmapped_management_value_flag", f"{count} schools")

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE,
                lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER,
                name VARCHAR, "group" VARCHAR)
        """)
        assert rows, "MEHE school layers have no in-scope schools"
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
