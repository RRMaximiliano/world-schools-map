"""Indonesia: Special Region of Yogyakarta (DIY) education department 2025 school layer."""
from __future__ import annotations

import json
import time
from collections import Counter
from math import isfinite
from urllib.parse import urlencode

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

SERVICE = ("https://geoportal.jogjaprov.go.id/server/rest/services/"
           "DIKPORA/DIY_34_DIKPORA_SEKOLAH_2025_PT/FeatureServer/0")
QUERY = f"{SERVICE}/query"
PAGE_SIZE = 2000
MAX_PAGES = 10
OUT_FIELDS = ("objectid,npsn,nama_sekol,bentuk_pen,status_s_1,keaktifan,"
              "lintang,bujur,kabupaten,kecamatan")
BBOX = (110.00, 110.86, -8.25, -7.50)

LEVELS = {
    "SD": "primary",
    "MI": "primary",
    "SPK SD": "primary",
    "SMP": "secondary",
    "MTs": "secondary",
    "SMPTK": "secondary",
    "SPK SMP": "secondary",
    "SMA": "secondary",
    "SMK": "secondary",
    "MA": "secondary",
    "SMTK": "secondary",
    "SPK SMA": "secondary",
    "SLB": "unknown",
}


def _page_url(offset: int) -> str:
    params = urlencode({
        "where": "1=1",
        "outFields": OUT_FIELDS,
        "outSR": "4326",
        "resultOffset": offset,
        "resultRecordCount": PAGE_SIZE,
        "orderByFields": "objectid ASC",
        "f": "json",
    })
    return f"{QUERY}?{params}"


META = {
    "source": "id_diy",
    "country_iso3": "IDN",
    "name": "DIY_34_DIKPORA_SEKOLAH_2025_PT (D.I. Yogyakarta schools, 2025)",
    "publisher": "Dinas Pendidikan, Pemuda, dan Olahraga (DIKPORA) Provinsi D.I. Yogyakarta",
    "url": "https://geoportal.jogjaprov.go.id/",
    "download_urls": [_page_url(0)],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2025,
    "coverage": "schools in Yogyakarta, including madrasahs",
    "notes": ("Published on Geoportal DIY's ArcGIS REST server (DIKPORA/DIY_34_DIKPORA_SEKOLAH_2025_PT). "
              "Includes primary, secondary, special-education schools and madrasahs (MI, MTs, MA) with NPSN, "
              "operating status (keaktifan) and Negeri/Swasta sector; private funding is not recorded."),
}


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    for page in range(MAX_PAGES):
        offset = page * PAGE_SIZE
        path = directory / f"diy-sekolah-2025-p{page}.json"
        if refresh or not path.exists():
            if page > 0:
                time.sleep(1)
        common.fetch(_page_url(offset), path, refresh=refresh, tries=2, timeout=60,
                     note=f"DIY DIKPORA 2025 schools FeatureServer page {page}")
        payload = json.loads(path.read_bytes())
        features = payload.get("features", [])
        if not payload.get("exceededTransferLimit") and len(features) < PAGE_SIZE:
            break


def _all_features():
    directory = raw_dir(META)
    for page in range(MAX_PAGES):
        path = directory / f"diy-sekolah-2025-p{page}.json"
        if not path.exists():
            break
        payload = json.loads(path.read_bytes())
        for feat in payload.get("features", []):
            yield feat


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    lon_min, lon_max, lat_min, lat_max = BBOX

    rows = []
    unmapped: Counter[str] = Counter()
    for feat in _all_features():
        a = feat["attributes"]
        oid = str(a.get("objectid"))
        npsn = (str(a.get("npsn") or "")).strip()
        record_id = npsn or f"objectid:{oid}"
        form = (a.get("bentuk_pen") or "").strip()
        level = LEVELS.get(form)
        if level is None:
            log.add(source, record_id, "register_out_of_scope", form)
            continue
        if a.get("keaktifan") != 1:
            log.add(source, record_id, "register_inactive", f"keaktifan={a.get('keaktifan')}")
            continue
        name = " ".join((a.get("nama_sekol") or "").split())
        if not npsn:
            log.add(source, record_id, "register_missing_school_id", name)
            continue
        geom = feat.get("geometry") or {}
        lat = geom.get("y")
        lon = geom.get("x")
        if lat is None or lon is None or not isfinite(lat) or not isfinite(lon) or (lat, lon) == (0, 0):
            log.add(source, record_id, "register_invalid_or_missing_coordinates", f"{lat},{lon}")
            continue
        if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
            log.add(source, record_id, "register_coordinates_outside_country", f"Outside DIY: {lat},{lon}")
            continue
        raw = (a.get("status_s_1") or "").strip().upper()
        # A private madrasah (MI, MTs, MA) or Christian school (SMPTK, SMTK) is run by a religious foundation: the
        # crosswalk keys these as STATUS|FORM, falling back to the status alone.
        category = crosswalk.get(f"{raw}|{form}") or crosswalk.get(raw)
        if f"{raw}|{form}" in crosswalk:
            raw = f"{raw}|{form}"
        if category is None:
            unmapped[raw] += 1
            category = {"mgmt_type": "unknown", "group": "unknown"}
        rows.append((source, npsn, META["country_iso3"], float(lat), float(lon), level, raw,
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
