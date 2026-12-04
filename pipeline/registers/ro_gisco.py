"""Romania's school network via Eurostat GISCO, matched by SIRUTA municipality."""
import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache

import duckdb
import shapely
from shapely.geometry import shape

import common
from registers import load_crosswalk, raw_dir, write_type_only

REGISTER = "https://gisco-services.ec.europa.eu/pub/education/2026/csv/RO.csv"
SIRUTA = ("https://raw.githubusercontent.com/romania/siruta/9b1b18693e6177935521c963b48bd274c394498f/"
          "data/latest/siruta.csv")
BOUNDARIES = ("https://raw.githubusercontent.com/National-Youth-Foundation/harta-romania-uat/"
              "e009c1a99d897d3c84bf777e4bfb79403e611040/data/lau/ro_admin_lau_simplified_polygon.geojson")
META = {
    "source": "ro_gisco",
    "country_iso3": "ROU",
    "kind": "type_only",
    "name": "Rețeaua școlară 2024–2025 (Eurostat GISCO 2026 release)",
    "publisher": "Romanian Ministry of Education via Eurostat GISCO",
    "url": "https://gisco-services.ec.europa.eu/pub/education/metadata.pdf",
    "download_urls": [REGISTER, SIRUTA, BOUNDARIES],
    "licence": "OGI-ROU-1.0 (schools and ANCPI boundaries); CC BY 4.0 (INS SIRUTA)",
    "licence_url": "https://gisco-services.ec.europa.eu/pub/education/metadata.pdf#page=6",
    "reference_year": 2025,
    "notes": ("GISCO lists 28 April 2025 as the reference date. Uses site names and public/private ownership. "
              "Locality names in GISCO join to the INS SIRUTA register within the county encoded in the SIIIR "
              "identifier, disambiguated by postal code where needed. The boundary mirror contains ANCPI "
              "municipalities and Bucharest sectors. GISCO point coordinates play no role in the join."),
}

FILES = {
    "schools-2026.csv": REGISTER,
    "siruta.csv": SIRUTA,
    "uat.geojson": BOUNDARIES,
}
SCHOOL_ID = re.compile(r"RO_(\d{1,2})\d{8}")
GENERIC_NAME_WORDS = {
    "scoala", "gimnaziala", "primara", "profesionala", "liceul", "teoretic", "tehnologic",
    "colegiul", "national", "tehnic", "numarul", "nr",
}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for name, url in FILES.items():
        common.fetch(url, d / name, refresh=refresh)


def _words(text):
    folded = unicodedata.normalize("NFKD", text.casefold())
    return re.findall(r"[a-z0-9]+", "".join(c for c in folded if not unicodedata.combining(c)))


def normalize(name) -> str:
    return "".join(word for word in _words(name or "") if word not in GENERIC_NAME_WORDS)


def _localities():
    localities = defaultdict(list)
    with (raw_dir(META) / "siruta.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["nivel"] not in {"2", "3"}:
                continue
            code = row["siruta"] if row["nivel"] == "2" or row["tip"] == "6" else row["siruta_parinte"]
            key = (row["judet_cod_numeric"], tuple(_words(row["nume"])))
            localities[key].append((code, row["cod_postal"].lstrip("0")))
    return localities


def _source_rows():
    with (raw_dir(META) / "schools-2026.csv").open(encoding="utf-8-sig", newline="") as stream:
        return sorted(csv.DictReader(stream), key=lambda row: row["id"])


@lru_cache(maxsize=1)
def _boundaries():
    data = json.loads((raw_dir(META) / "uat.geojson").read_text(encoding="utf-8"))
    features = sorted(data["features"], key=lambda f: int(f["properties"]["natCode"]))
    codes = [str(f["properties"]["natCode"]) for f in features]
    return codes, shapely.STRtree([shape(f["geometry"]) for f in features])


def admin_codes(lat, lon) -> list:
    codes, tree = _boundaries()
    points, polygons = tree.query(shapely.points(lon, lat), predicate="intersects")
    out = [None] * len(lat)
    for i, j in sorted(zip(points, polygons)):
        if out[i] is None:
            out[i] = codes[j]
    return out


def build(log: common.DropLog) -> dict:
    src = META["source"]
    crosswalk = load_crosswalk(src)
    localities = _localities()
    boundary_codes = set(_boundaries()[0])
    sites = {}
    unmapped = Counter()
    for row in _source_rows():
        sid = row["id"]
        levels = set(row["levels"].split("-")) & {"1", "2", "3"}
        if not levels:
            reason = "register_out_of_scope" if row["levels"] else "register_level_not_stated"
            log.add(src, sid, reason, row["levels"])
            continue
        id_match = SCHOOL_ID.fullmatch(sid)
        candidates = localities.get((id_match[1], tuple(_words(row["city"]))), []) if id_match else []
        codes = {code for code, _ in candidates}
        if len(codes) > 1 and (postcode := row["postcode"].lstrip("0")):
            codes = {code for code, postal in candidates if postal == postcode}
        if len(codes) != 1 or not codes <= boundary_codes:
            log.add(src, sid, "register_no_unique_municipality", f"{row['city']} ({row['postcode']})")
            continue
        code = codes.pop()
        name = row["site_name"].strip() or row["name"].strip()
        raw = row["public_private"].strip()
        address = tuple(row[field].strip() for field in ("city", "street", "house_number", "address", "postcode"))
        key = (code, name, address, raw) if address[1] or address[3] else (sid,)
        if key in sites:
            prior = sites[key]
            prior[3].update(levels)
            log.add(src, sid, "register_collapsed_to_site", prior[0])
        else:
            sites[key] = (sid, code, name, levels, raw)

    records = []
    for sid, code, name, levels, raw in sites.values():
        level = "primary" if levels == {"1"} else "multiple" if "1" in levels else "secondary"
        classification = crosswalk.get(raw)
        if classification is None:
            unmapped[raw] += 1
            classification = {"mgmt_type": "unknown", "group": "unknown"}
        records.append((src, sid, META["country_iso3"], code, name, level, raw,
                        classification["mgmt_type"], META["reference_year"], classification["group"]))
    for value, count in sorted(unmapped.items()):
        log.add(src, value, "register_unmapped_management_value_flag", f"{count} schools")
    with duckdb.connect() as con:
        con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
            name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)""")
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", records)
        return write_type_only(con, "reg", META, log)
