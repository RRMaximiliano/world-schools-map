"""Israel: the Tel Aviv-Yafo municipality's 2026–27 school locations."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from urllib.parse import urlencode

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

LAYER = "https://gisn.tel-aviv.gov.il/ArcGIS/rest/services/WM/IView2WM/MapServer/461"
FIELDS = ("oid_mosad,k_mosad,shem_mosad,shem_rechov,ms_bait,k_memshalti,t_peilut,t_shlav_chinuch,"
          "me_kita,ad_kita,t_zerem,t_sug_chinuch,t_baalut,t_mikum,heara,k_shnat_limud")
QUERY = urlencode({"where": "1=1", "outFields": FIELDS, "outSR": 4326, "f": "geojson"})
URL = f"{LAYER}/query?{QUERY}"
FILE = "schools-2026.geojson"
META = {
    "source": "il_tlv",
    "country_iso3": "ISR",
    "name": "Tel Aviv-Yafo Schools 5787 (2026–27)",
    "publisher": "Tel Aviv-Yafo Municipality",
    "url": LAYER,
    "download_urls": [URL],
    "licence": "Tel Aviv-Yafo Open Data terms (attribution)",
    "licence_url": "https://opendatasource.tel-aviv.gov.il/en/Pages/faq.aspx",
    "reference_year": 2026,
    "coverage": "Tel Aviv-Yafo municipality only",
    "notes": ("The municipal layer publishes activity, grade span and ownership. School divisions that share "
              "a Ministry code and coordinates are combined. Conflicting ownership across divisions is "
              "reported as unknown; curriculum stream is separate from control."),
}

BBOX = (34.72, 34.87, 32.01, 32.16)


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note="Municipal school map, 5787 (2026–27)")


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    data = json.loads((raw_dir(META) / FILE).read_text(encoding="utf-8"))
    if data.get("type") != "FeatureCollection" or data.get("exceededTransferLimit"):
        raise ValueError("Tel Aviv-Yafo school query did not return a complete feature collection")
    sites = defaultdict(list)
    lon_min, lon_max, lat_min, lat_max = BBOX
    for feature in data["features"]:
        row = feature["properties"]
        sid = str(row["k_mosad"])
        if row["t_peilut"] != "פעיל":
            log.add(source, sid, "register_inactive", row["t_peilut"])
            continue
        start, end = row["me_kita"], row["ad_kita"]
        if row["t_mikum"] != "תל-אביב-יפו" or start is None or end is None or not (1 <= start <= 12 and end >= 1):
            log.add(source, sid, "register_out_of_scope", row["shem_mosad"])
            continue
        lon, lat = feature["geometry"]["coordinates"] if feature["geometry"] else (None, None)
        if lon is not None and lat is not None and (lon, lat) != (0, 0):
            if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
                log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
        national_code = (row["k_memshalti"] or "").strip()
        key = (national_code or sid, lon, lat, "" if national_code and lon is not None else sid)
        sites[key].append(row)
    rows = []
    unmapped = Counter()
    for (_, lon, lat, _), group in sites.items():
        group.sort(key=lambda row: (len(row["shem_mosad"].strip()), row["k_mosad"]))
        school = group[0]
        sid = str(school["k_mosad"])
        for duplicate in group[1:]:
            log.add(source, str(duplicate["k_mosad"]), "register_collapsed_to_site", sid)
        primary = min(row["me_kita"] for row in group) <= 6
        secondary = max(row["ad_kita"] for row in group) >= 7
        level = "multiple" if primary and secondary else "primary" if primary else "secondary"
        raw_values = sorted({row["t_baalut"] or "לא ידוע" for row in group})
        categories = set()
        for value in raw_values:
            category = crosswalk.get(value)
            if category is None:
                unmapped[value] += 1
                category = {"mgmt_type": "unknown", "group": "unknown"}
            categories.add((category["mgmt_type"], category["group"]))
        mgmt, group_name = categories.pop() if len(categories) == 1 else ("unknown", "unknown")
        if categories:
            log.add(source, sid, "register_conflicting_management_flag", " | ".join(raw_values))
        rows.append((source, sid, META["country_iso3"], lat, lon, level, " | ".join(raw_values),
                     mgmt, META["reference_year"], school["shem_mosad"].strip(), group_name))
    for value, count in sorted(unmapped.items()):
        log.add(source, value, "register_unmapped_management_value_flag", f"{count} schools")
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
