"""Indonesia: BIG (Badan Informasi Geospasial) 1:25,000 RBI school points (Aceh, Riau, Jambi, Lampung, Babel, Kalimantan, Sulawesi, Papua)."""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from math import isfinite
from urllib.parse import urlencode

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

BASE = "https://geoservices.big.go.id/rbi/rest/services/BANGUNANDANFASUM"
BBOX = (94.9, 141.1, -11.1, 6.1)

# Bounding boxes already covered by local Indonesian registers with management fields.
EXCLUDED_AREAS = [
    ("id_samarinda", (116.98, 117.38, -0.70, -0.24)),
    ("id_banjarmasin", (114.50, 114.70, -3.40, -3.22)),
]

# (short_tag, service_name, layer_id, schema, oid_field, supports_pagination, year)
SERVICES = [
    ("aceh01", "RBI_2014_25K_ACEH01_BANGUNANFASUM", 0, "KODE", "OBJECTID", True, 2014),
    ("aceh04", "RBI_2014_25K_ACEH04_BANGUNANFASUM", 0, "KODE", "OBJECTID", True, 2014),
    ("aceh05", "RBI_2014_25K_ACEH05_BANGUNANFASUM", 0, "KODE", "OBJECTID", True, 2014),
    ("aceh07", "RBI_2014_25K_ACEH07_BANGUNANFASUM", 0, "KODE", "OBJECTID", True, 2014),
    ("aceh09", "RBI_2014_25K_ACEH09_BANGUNANFASUM", 0, "KODE", "OBJECTID", True, 2014),
    ("aceh2013", "RBI_25K_2013_ACEH_BANGUNANFASUM", 0, "KODE", "FID", False, 2013),
    ("al_lampung", "RBI_2014_25K_AL_LAMPUNG_BANGUNANFASUM", 0, "KODE", "OBJECTID", True, 2014),
    ("lampung02", "RBI_2014_25K_LAMPUNG02_BANGUNANFASUM", 0, "KODE", "OBJECTID", True, 2014),
    ("lampung03", "RBI_2014_25K_LAMPUNG03_BANGUNANFASUM", 0, "KODE", "OBJECTID", True, 2014),
    ("lampung05", "RBI_2014_25K_LAMPUNG05_BANGUNANFASUM", 0, "KODE", "OBJECTID", True, 2014),
    ("babel01", "RBI_2014_25K_BABEL01_BANGUNANFASUM", 0, "KODE", "OBJECTID", True, 2014),
    ("babel02", "RBI_2014_25K_BABEL02_BANGUNANFASUM", 0, "KODE", "OBJECTID", True, 2014),
    ("riau_jambi", "RBI_2018_25K_RIAU_JAMBI_BANGUNANFASUM", 1, "FCODE", "OBJECTID", True, 2018),
    ("kal01", "RBI_2016_25K_KALIMANTAN01_BANGUNANFASUM", 0, "FCODE", "OBJECTID", True, 2016),
    ("kal02", "RBI_2016_25K_KALIMANTAN02_BANGUNANFASUM", 1, "FCODE", "OBJECTID", True, 2016),
    ("kal04", "RBI_2016_25K_KALIMANTAN04_BANGUNANFASUM", 1, "FCODE", "OBJECTID", True, 2016),
    ("munabuton01", "RBI_2014_25K_MUNABUTON01_BANGUNANFASUM", 0, "KODE", "OBJECTID", True, 2014),
    ("munabuton02", "RBI_2014_25K_MUNABUTON02_BANGUNANFASUM", 0, "KODE", "OBJECTID", True, 2014),
    ("sultra", "RBI_2014_25K_SULAWESITENGGARA_BANGUNANFASUM", 0, "KODE", "FID", False, 2014),
    ("sul_2013", "RBI_25K_2013_SULAWESI_BANGUNANFASUM", 0, "KODE", "FID", False, 2013),
    ("sul_p01", "RBI_25K_2013_SULAWESI_PAKET01_BANGUNANFASUM", 0, "KODE", "FID", False, 2013),
    ("sul_p02", "RBI_25K_2013_SULAWESI_PAKET02_BANGUNANFASUM", 0, "KODE", "FID", False, 2013),
    ("sul_p05", "RBI_25K_2013_SULAWESI_PAKET05_BANGUNANFASUM_PT", 0, "KODE", "FID", False, 2013),
    ("sul_p06", "RBI_25K_2013_SULAWESI_PAKET06_BANGUNANFASUM_PT", 0, "KODE", "FID", False, 2013),
    ("sul_p07", "RBI_25K_2013_SULAWESI_PAKET07_BANGUNANFASUM", 0, "KODE", "FID", False, 2013),
    ("sul_p10", "RBI_25K_2013_SULAWESI_PAKET10_BANGUNANFASUM", 0, "KODE", "FID", False, 2013),
    ("sul_p11", "RBI_25K_2013_SULAWESI_PAKET11_BANGUNANFASUM_PT", 0, "KODE", "FID", False, 2013),
    ("sul_p14", "RBI_25K_2013_SULAWESI_PAKET14_BANGUNANFASUM", 1, "KODE", "FID", False, 2013),
    ("sul_p15", "RBI_25K_2013_SULAWESI_PAKET15_BANGUNANFASUM_PT", 0, "KODE", "FID", False, 2013),
    ("sul_p18", "RBI_25K_2013_SULAWESI_PAKET18_BANGUNANFASUM", 0, "KODE", "FID", False, 2013),
    ("sul_p19", "RBI_25K_2013_SULAWESI_PAKET19_BANGUNANFASUM", 0, "KODE", "FID", False, 2013),
    ("sul_p23", "RBI_25K_2013_SULAWESI_PAKET23_BANGUNANFASUM", 0, "KODE", "FID", False, 2013),
    ("papua01", "RBI_2016_25K_PAPUA01_BANGUNANFASUM", 0, "FCODE", "OBJECTID", True, 2016),
    ("papua02", "RBI_2016_25K_PAPUA02_BANGUNANFASUM", 1, "FCODE", "OBJECTID", True, 2016),
    ("papua04", "RBI_2016_25K_PAPUA04_BANGUNANFASUM", 1, "FCODE", "OBJECTID", True, 2016),
    ("papua05", "RBI_2016_25K_PAPUA05_BANGUNANFASUM", 0, "FCODE", "OBJECTID", True, 2016),
    ("papua06", "RBI_2016_25K_PAPUA06_BANGUNANFASUM", 1, "FCODE", "OBJECTID", True, 2016),
    ("papua10", "RBI_2016_25K_PAPUA10_BANGUNANFASUM", 1, "FCODE", "OBJECTID", True, 2016),
]

KODE_WHERE = "KODE_UNSUR IN ('10604','10606','10608','10620')"
FCODE_WHERE = "FCODE IN ('GE002004','GE002006','GE002008')"

LEVELS = {
    "10608": "primary",
    "10606": "secondary",
    "10604": "secondary",
    "10620": "unknown",
    "GE002008": "primary",
    "GE002006": "secondary",
    "GE002004": "secondary",
}

PAGE_SIZE = 1000

META = {
    "source": "id_big_rbi",
    "country_iso3": "IDN",
    "name": "Peta Rupabumi Indonesia (RBI) 1:25,000 Bangunan & Fasilitas Umum — Pendidikan (2013–2018)",
    "publisher": "Badan Informasi Geospasial (BIG)",
    "url": "https://geoservices.big.go.id/rbi/rest/services/BANGUNANDANFASUM",
    "download_urls": [f"{BASE}/{svc}/MapServer/{lid}/query" for _, svc, lid, _, _, _, _ in SERVICES],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2016,
    "coverage": "schools (incl. madrasahs) in BIG 1:25,000 RBI packets across Aceh, Riau, Jambi, Lampung, Bangka Belitung, Kalimantan (excl. Samarinda and Banjarmasin), Sulawesi and Papua",
    "notes": ("Official 1:25,000 Rupabumi Indonesia topographic MapServers published openly by BIG. "
              "Keeps formal primary (SD/MI), lower secondary (SMP/MTs), upper secondary (SMA/SMK/MA) "
              "and special-education (SLB) school points; drops preschools, universities, offices and "
              "libraries by KUGI/RBI code. Locations only (no management field). Points inside "
              "Samarinda and Banjarmasin are excluded to avoid duplicating local registers; overlapping "
              "cross-packet duplicates within 150 m with the same normalised name and level are collapsed."),
}


def _query_url(svc: str, lid: int, params: dict) -> str:
    return f"{BASE}/{svc}/MapServer/{lid}/query?{urlencode(params)}"


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    for tag, svc, lid, schema, oid_f, pag, _ in SERVICES:
        where = KODE_WHERE if schema == "KODE" else FCODE_WHERE
        out_fields = f"{oid_f},KODE_UNSUR,TOPONIM" if schema == "KODE" else f"{oid_f},FCODE,NAMOBJ"
        if pag:
            for page in range(30):
                path = directory / f"{tag}-p{page:02d}.json"
                if refresh or not path.exists():
                    time.sleep(0.25)
                url = _query_url(svc, lid, {
                    "where": where,
                    "outFields": out_fields,
                    "outSR": "4326",
                    "resultOffset": page * PAGE_SIZE,
                    "resultRecordCount": PAGE_SIZE,
                    "orderByFields": f"{oid_f} ASC",
                    "f": "json",
                })
                common.fetch(url, path, refresh=refresh, tries=3, timeout=90,
                             note=f"BIG RBI {tag} page {page}")
                payload = json.loads(path.read_bytes())
                feats = payload.get("features", [])
                if not payload.get("exceededTransferLimit") and len(feats) < PAGE_SIZE:
                    break
        else:
            ids_path = directory / f"{tag}-ids.json"
            if refresh or not ids_path.exists():
                time.sleep(0.25)
            common.fetch(_query_url(svc, lid, {
                "where": where,
                "returnIdsOnly": "true",
                "f": "json",
            }), ids_path, refresh=refresh, tries=3, timeout=90, note=f"BIG RBI {tag} object IDs")
            ids = sorted(json.loads(ids_path.read_bytes()).get("objectIds") or [])
            for page, start in enumerate(range(0, len(ids), PAGE_SIZE)):
                chunk = ids[start:start + PAGE_SIZE]
                lo, hi = chunk[0], chunk[-1]
                path = directory / f"{tag}-p{page:02d}.json"
                if refresh or not path.exists():
                    time.sleep(0.25)
                url = _query_url(svc, lid, {
                    "where": f"{where} AND {oid_f} >= {lo} AND {oid_f} <= {hi}",
                    "outFields": out_fields,
                    "outSR": "4326",
                    "f": "json",
                })
                common.fetch(url, path, refresh=refresh, tries=3, timeout=90,
                             note=f"BIG RBI {tag} slice {page}")


def _norm_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def _dist_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    return (((lat1 - lat2) ** 2 + (lon1 - lon2) ** 2) ** 0.5) * 111_000


def build(log: DropLog) -> dict:
    source = META["source"]
    raw_mgmt = "No management field"
    category = load_crosswalk(source)[raw_mgmt]
    lon_min, lon_max, lat_min, lat_max = BBOX
    directory = raw_dir(META)

    candidates = []
    coord_counts: Counter[tuple[float, float]] = Counter()
    for tag, _, _, schema, oid_f, _, year in SERVICES:
        for page in range(30):
            path = directory / f"{tag}-p{page:02d}.json"
            if not path.exists():
                break
            payload = json.loads(path.read_bytes())
            feats = payload.get("features", [])
            feats.sort(key=lambda f: int(f["attributes"][oid_f]))
            for feat in feats:
                a = feat["attributes"]
                oid = a[oid_f]
                sid = f"{tag}:{oid}"
                code = str(a.get("KODE_UNSUR" if schema == "KODE" else "FCODE") or "").strip()
                level = LEVELS.get(code)
                if level is None:
                    log.add(source, sid, "register_out_of_scope", code)
                    continue
                name = " ".join(str(a.get("TOPONIM" if schema == "KODE" else "NAMOBJ") or "").split())
                geom = feat.get("geometry") or {}
                lon, lat = geom.get("x"), geom.get("y")
                if lat is None or lon is None or not isfinite(lat) or not isfinite(lon) or (abs(lat) < 1e-6 and abs(lon) < 1e-6):
                    log.add(source, sid, "register_invalid_or_missing_coordinates", f"{lat},{lon}")
                    continue
                if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
                    log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                    continue
                excluded = None
                for area_name, (xl0, xl1, yl0, yl1) in EXCLUDED_AREAS:
                    if xl0 <= lon <= xl1 and yl0 <= lat <= yl1:
                        excluded = area_name
                        break
                if excluded:
                    log.add(source, sid, "register_covered_by_local_register", excluded)
                    continue
                pt = (round(float(lat), 5), round(float(lon), 5))
                coord_counts[pt] += 1
                candidates.append((sid, float(lat), float(lon), pt, level, year, name or None))

    # Collapse cross-packet duplicates (same normalized name + level within 150 m) and drop >=3 reused coords
    seen_named: dict[tuple[str, str], list[tuple[str, float, float]]] = {}
    rows = []
    for sid, lat, lon, pt, level, year, name in candidates:
        n_shared = coord_counts[pt]
        if n_shared >= 3:
            log.add(source, sid, "register_reused_coordinates", f"{n_shared} records at {pt[0]},{pt[1]}")
            continue
        if name:
            key = (_norm_name(name), level)
            if key[0]:
                prev = next((p[0] for p in seen_named.get(key, []) if _dist_m(lat, lon, p[1], p[2]) <= 150), None)
                if prev is not None:
                    log.add(source, sid, "register_collapsed_to_site", prev)
                    continue
                seen_named.setdefault(key, []).append((sid, lat, lon))
        rows.append((source, sid, META["country_iso3"], lat, lon, level, raw_mgmt,
                     category["mgmt_type"], year, name, category["group"]))

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
