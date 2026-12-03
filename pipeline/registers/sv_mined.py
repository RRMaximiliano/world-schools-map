"""El Salvador's CE 5K 2025 national school-site layer."""
from __future__ import annotations

from collections import Counter
import json
import math
import re
from time import sleep
from urllib.parse import urlencode

import duckdb

from common import DropLog, fetch as fetch_file
from registers import load_crosswalk, raw_dir, write_points

QUERY = "https://services3.arcgis.com/bKEnJBoC9duIedgY/arcgis/rest/services/CE_5K_2025/FeatureServer/0/query"
OFFSETS = range(0, 6000, 1000)
FIELDS = ("FID,CÓDIGO_CE,CÓD_CE,NOMBRE_CE,TIPO_DE_SE,SECTOR,CLASIFICAC,SUBVENCION,DESCRIPCIO,GRADOS,"
          "MATR__INIC,MATR__BAS_,MATR__BA_1,MATR__BA_2,MATR__MEDI,TURNO,MODALIDAD")


def page_url(offset: int) -> str:
    query = urlencode(dict(f="json", where="1=1", outFields=FIELDS, outSR=4326, orderByFields="FID",
                           resultRecordCount=1000, resultOffset=offset))
    return QUERY + "?" + query


META = {
    "source": "sv_mined",
    "country_iso3": "SLV",
    "name": "CE 5K 2025, Centros Escolares",
    "publisher": "Gobierno de El Salvador, dashboard linked by Recursos de Educación",
    "url": "https://sites.google.com/goes.gob.sv/bd-educacion-sv",
    "download_urls": [page_url(offset) for offset in OFFSETS],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2025,
    "notes": "Use the national school layer published through the Centros Escolares dashboard. Exclude flexible "
             "education sites, family circles, early-childhood centres and pre-primary-only grade offers. "
             "Keep known private school records whose grade levels are blank and flag their level as unknown. "
             "Funding and operator type come from CLASIFICAC, cross-checked against SECTOR and SUBVENCION.",
}


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    for offset in OFFSETS:
        fetch_file(page_url(offset), directory / f"ce-2025-{offset}.json", refresh=refresh)
        if refresh:
            sleep(0.35)


def build(log: DropLog) -> dict:
    source = META["source"]
    directory = raw_dir(META)
    crosswalk = load_crosswalk(source)
    rows = []
    seen = set()
    unmapped = Counter()
    for offset in OFFSETS:
        data = json.loads((directory / f"ce-2025-{offset}.json").read_text())
        assert data["spatialReference"]["wkid"] == 4326
        assert bool(data.get("exceededTransferLimit")) == (offset != OFFSETS[-1]), (
            f"{source}: check query pagination"
        )
        for point in data["features"]:
            p = point["attributes"]
            site = p["CÓDIGO_CE"].strip()
            if not site or site in seen:
                raise ValueError(f"{source}: missing or repeated school code {site!r}")
            seen.add(site)
            grades = (p["GRADOS"] or "").strip()
            school_type = p["TIPO_DE_SE"]
            management = p["CLASIFICAC"].strip()
            sector = p["SECTOR"].strip()
            subsidy = (p["SUBVENCION"] or "").strip()
            primary = bool(re.search(r"\bB[1-6]\b", grades))
            secondary = bool(re.search(r"\b(?:B[7-9]|M[1-4])\b", grades))
            special = p["MODALIDAD"] == "IEE"
            private_without_level = school_type == "CED_PRI" and not grades
            if (school_type not in {"CED_OFI", "CED_PRI"} or p["MODALIDAD"] == "FLEXIBLE"
                    or not (primary or secondary or special or private_without_level)):
                log.add(source, site, "register_out_of_scope", f"{school_type}|{p['MODALIDAD']}|{grades}")
                continue
            level = ("multiple" if primary and secondary else "primary" if primary
                     else "secondary" if secondary else "unknown")
            xy = point.get("geometry") or {}
            lat, lon = xy.get("y"), xy.get("x")
            if (lat is not None and lon is not None and math.isfinite(lat) and math.isfinite(lon)
                    and (lat, lon) != (0, 0) and not (13 <= lat <= 14.6 and -90.2 <= lon <= -87.6)):
                log.add(source, site, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
            if private_without_level:
                log.add(source, site, "register_missing_level_flag", "private centre without GRADOS")
            raw = f"{management}|{sector}|{subsidy}"
            mapping = crosswalk.get(raw)
            if mapping is None:
                unmapped[raw] += 1
                mapping = {"mgmt_type": "unknown", "group": "unknown"}
            rows.append((source, site, "SLV", lat, lon, level, raw, mapping["mgmt_type"], 2025,
                         p["NOMBRE_CE"], mapping["group"]))

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} sites")
    with duckdb.connect() as con:
        con.execute('CREATE TABLE points (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, '
                    'lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, '
                    'name VARCHAR, "group" VARCHAR)')
        con.executemany("INSERT INTO points VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        stats = write_points(con, "points", META, log)
    return {**stats, "n_register_sites": len(seen)}
