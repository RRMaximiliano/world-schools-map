"""Taiwan: school directories joined to municipal boundaries by postal code."""
from __future__ import annotations

import csv
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from functools import lru_cache

import duckdb
import numpy as np
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

PRIMARY = "https://stats.moe.gov.tw/files/school/115/e1_new.csv"
JUNIOR = "https://stats.moe.gov.tw/files/opendata/j1_new.csv"
HIGH = "https://stats.moe.gov.tw/files/school/115/high.csv"
BOUNDARIES = "https://www.post.gov.tw/post/download/TOWN_MOI.kml"
BOUNDARY_FILE = "taiwan-zipcode-towns.kml"
SCHOOLS = {
    PRIMARY: ("moe-primary-2026.csv", "primary"),
    JUNIOR: ("moe-junior-latest.csv", "secondary"),
    HIGH: ("moe-high-2026.csv", "secondary"),
}

META = {
    "source": "tw_moe",
    "country_iso3": "TWN",
    "kind": "type_only",
    "name": "Ministry of Education Primary and Secondary School Directories",
    "publisher": "Ministry of Education and Chunghwa Post",
    "url": "https://data.gov.tw/dataset/6087",
    "download_urls": [*SCHOOLS, BOUNDARIES],
    "licence": "Taiwan Open Government Data Licence 1.0",
    "licence_url": "https://data.gov.tw/license",
    "reference_year": 2026,
    "coverage": "2026 primary and secondary directories, matched by township postal code",
    "notes": ("School-year 115 records in the primary, junior secondary and senior secondary directories, "
              "including technical high schools. Uses the three-digit township code at the start of the "
              "address and municipal polygons with the same code from Chunghwa Post dataset 37759."),
}

POSTCODE = re.compile(r"^\[(\d{3})\]")
OPERATOR_PREFIX = re.compile(r"^(?:(?:[\u4e00-\u9fff]{2})?[縣市]立|國立|私立|公立)")
SUFFIXES = {"國民中學": "國中", "國民小學": "國小", "高級中學": "中學", "高級中等學校": "中學", "高中": "中學",
            "高級職業學校": "高職", "國民中小學": "國中小"}


def fetch(refresh: bool) -> None:
    for url, (name, _) in SCHOOLS.items():
        common.fetch(url, raw_dir(META) / name, refresh=refresh, note="Ministry school directory, school year 115")
    common.fetch(BOUNDARIES, raw_dir(META) / BOUNDARY_FILE, refresh=refresh,
                 note="Chunghwa Post township boundaries and three-digit postal codes")
    boundary_index.cache_clear()


def normalize(name: str) -> str:
    text = unicodedata.normalize("NFKC", name or "").replace("台", "臺").strip()
    text = OPERATOR_PREFIX.sub("", text)
    text = text.replace("國(中)小", "國中小").replace("國中(小)", "國中小")
    for long, short in SUFFIXES.items():
        if text.endswith(long):
            text = text[:-len(long)] + short
            break
    return re.sub(r"[\W_]+", "", text).lower()


def ring(boundary: ET.Element) -> list[tuple[float, float]]:
    coordinates = boundary.findtext("{*}LinearRing/{*}coordinates", "")
    return [tuple(map(float, c.split(",")[:2])) for c in coordinates.split()]


@lru_cache(maxsize=1)
def boundary_index() -> tuple[np.ndarray, shapely.STRtree]:
    path = raw_dir(META) / BOUNDARY_FILE
    codes = []
    shapes = []
    for place in ET.parse(path).findall(".//{*}Placemark"):
        attrs = {item.attrib["name"]: item.text for item in place.findall(".//{*}SimpleData")}
        code = attrs["ZIPCODE"]
        for polygon in place.findall(".//{*}Polygon"):
            exterior = ring(polygon.find("{*}outerBoundaryIs"))
            holes = [ring(boundary) for boundary in polygon.findall("{*}innerBoundaryIs")]
            shape = shapely.Polygon(exterior, holes)
            codes.append(code)
            shapes.append(shape)
    if not codes:
        raise ValueError("No postal boundaries were loaded")
    return np.asarray(codes, dtype=object), shapely.STRtree(shapes)


def admin_codes(lat, lon) -> list:
    codes, tree = boundary_index()
    matches: dict[int, set[str]] = {}
    points = shapely.points(np.asarray(lon, dtype=float), np.asarray(lat, dtype=float))
    point_indices, geometry_indices = tree.query(points, predicate="intersects")
    for point_index, code in zip(point_indices.tolist(), codes[geometry_indices].tolist()):
        matches.setdefault(point_index, set()).add(code)
    return [next(iter(matches[i])) if len(matches.get(i, ())) == 1 else None for i in range(len(points))]


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    codes = frozenset(boundary_index()[0])
    rows = {}
    unmapped: Counter[str] = Counter()
    for name, level in SCHOOLS.values():
        with (raw_dir(META) / name).open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                sid = row["代碼"]
                if row["學年度"] == "高中部尚未招生":
                    log.add(source, f"{name}:inactive", "register_inactive", row["學年度"])
                if row["學年度"] != "115":
                    continue
                title = row["學校名稱"].strip()
                if "進修學校" in title:
                    log.add(source, sid, "register_out_of_scope", title)
                    continue
                address = row["地址"]
                postcode = POSTCODE.match(address)
                if postcode is None or postcode[1] not in codes:
                    log.add(source, sid, "register_no_municipality_or_name", address)
                    continue
                code = postcode[1]
                raw = row["公/私立"]
                category = crosswalk.get(raw)
                if category is None:
                    unmapped[raw] += 1
                    category = {"mgmt_type": "unknown", "group": "unknown"}
                key = (address, normalize(title), raw)
                if key in rows:
                    previous = rows[key]
                    combined_level = level if previous[4] == level else "multiple"
                    rows[key] = (*previous[:4], combined_level, *previous[5:])
                    log.add(source, sid, "register_collapsed_to_site", f"Same site as {previous[1]}")
                    continue
                rows[key] = (source, sid, META["country_iso3"], code, level, title, raw,
                             category["mgmt_type"], META["reference_year"], category["group"])
    for value, count in sorted(unmapped.items()):
        log.add(source, value, "register_unmapped_management_value_flag", f"{count} schools")
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
                level VARCHAR, name VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", list(rows.values()))
        return write_type_only(con, "reg", META, log)
