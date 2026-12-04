"""Pakistan: Sindh Education Foundation (SEF) publicly funded private partner schools map."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

MID = "1Lg8B1NQekLEimO-W18riewrJUT4fRD4"
URL = f"https://www.google.com/maps/d/kml?mid={MID}&forcekml=1"
FILE = "sef-sindh-schools-2026-12.kml"
BBOX = (66.50, 71.20, 23.60, 28.60)

META = {
    "source": "pk_sef",
    "country_iso3": "PAK",
    "name": "Sindh Education Foundation Partner Schools Map",
    "publisher": "Sindh Education Foundation (SEF), Government of Sindh",
    "url": "https://www.sef.org.pk/school-data",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "SEF private partner schools in seven Sindh districts (Badin, Dadu, Hyderabad, Jamshoro, Matiari, Sujawal, Thatta)",
    "notes": ("KML export of the official Google My Maps layer embedded on sef.org.pk/school-data. "
              "Lists privately managed schools publicly funded by SEF (FAS, PSP, Microschool); does not "
              "overlap pk_darbar (public schools only). Adult/adolescent non-formal learning centres "
              "(AALTP) are dropped as out of scope."),
}

LEVELS = {
    "Primary": "primary",
    "Elementary": "unknown",       # Grades 1-8 combined in Pakistan
    "Middle": "secondary",
    "High School": "secondary",
    "Secondary": "secondary",
    "Higher Secondary": "secondary",
    "DNA": "unknown",
}
NON_FORMAL_CATS = {"AALTP"}
KML_NS = {"kml": "http://www.opengis.net/kml/2.2"}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=2, timeout=60,
                 note="Sindh Education Foundation embedded map KML, December 2026")


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    lon_min, lon_max, lat_min, lat_max = BBOX

    root = ET.fromstring((raw_dir(META) / FILE).read_bytes())
    rows = []
    unmapped: Counter[str] = Counter()

    for idx, pm in enumerate(root.findall(".//kml:Placemark", KML_NS), start=1):
        raw_name = " ".join((pm.findtext("kml:name", "", KML_NS) or "").split())
        desc = pm.findtext("kml:description", "", KML_NS) or ""
        m_code = re.search(r"School Code\s+([^\s<]+)", desc)
        m_lvl = re.search(r"Level\s+([A-Za-z ]+?)(?:\s*<br|$)", desc)
        m_cat = re.search(r"Category\s+([A-Za-z0-9_-]+)", desc)
        m_dis = re.search(r"District\s+([A-Za-z ]+?)(?:\s*<br|$)", desc)

        code = (m_code.group(1) if m_code else raw_name).strip()
        sid = code or f"placemark:{idx}"
        cat = (m_cat.group(1) if m_cat else "").strip()
        lvl_raw = (m_lvl.group(1) if m_lvl else "").strip()
        dist = (m_dis.group(1) if m_dis else "").strip()

        if not cat and not lvl_raw:
            log.add(source, sid, "register_out_of_scope", f"non-school marker: {raw_name}")
            continue
        if cat in NON_FORMAL_CATS:
            log.add(source, sid, "register_out_of_scope", f"non-formal category: {cat}")
            continue

        level = LEVELS.get(lvl_raw, "unknown")
        coord_txt = (pm.findtext(".//kml:coordinates", "", KML_NS) or "").strip()
        parts = coord_txt.split(",")
        try:
            lon, lat = float(parts[0]), float(parts[1])
        except (ValueError, IndexError):
            log.add(source, sid, "register_invalid_or_missing_coordinates", coord_txt)
            continue
        if (abs(lat) < 1e-6 and abs(lon) < 1e-6):
            log.add(source, sid, "register_invalid_or_missing_coordinates", coord_txt)
            continue
        if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
            log.add(source, sid, "register_coordinates_outside_country", f"Outside Sindh: {lat},{lon}")
            continue

        category = crosswalk.get(cat)
        if category is None:
            unmapped[cat] += 1
            category = {"mgmt_type": "unknown", "group": "unknown"}

        name = f"SEF {cat} {code}" + (f" ({dist})" if dist else "")
        rows.append((source, sid, META["country_iso3"], lat, lon, level, cat,
                     category["mgmt_type"], META["reference_year"], name, category["group"]))

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} schools")

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
