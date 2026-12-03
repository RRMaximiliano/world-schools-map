"""Ecuador's October 2021 MINEDUC AMIE points published by Gestión de Riesgos."""
from __future__ import annotations

from collections import Counter
import json
import math
import re
from time import sleep
import unicodedata
from urllib.parse import urlencode

import duckdb

from common import DropLog, fetch as fetch_file
from registers import load_crosswalk, raw_dir, write_points

LAYER = "https://sgrportal.gestionderiesgos.gob.ec/server/rest/services/institucion_educativa_enterprise/MapServer"
OFFSETS = range(0, 16000, 2000)


def page_url(offset: int) -> str:
    parameters = urlencode(dict(f="json", where="1=1", outFields="objectid,cod_amie,nom_instit,nom_sosten,tipo_educa,sub_tipo_d",
                                outSR=4326, orderByFields="objectid", resultRecordCount=2000, resultOffset=offset))
    return f"{LAYER}/0/query?{parameters}"


META = {
    "source": "ec_amie",
    "country_iso3": "ECU",
    "name": "Instituciones educativas AMIE georreferenciadas, octubre de 2021",
    "publisher": "Ministerio de Educación, published by Gestión de Riesgos, Ecuador",
    "url": LAYER + "/info/iteminfo",
    "download_urls": [page_url(offset) for offset in OFFSETS],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2021,
    "notes": "2021 MINEDUC points, matched to scope using the institution type in the official denomination "
             "under LOEI Reglamento Art. 39 (MINEDUC-MINEDUC-2020-00038-A). Ambiguous denominations and "
             "adult or unfinished schooling are excluded. The layer has no operator affiliation or closure field.",
}

BASIC = re.compile(r"^(?:ESCUELA(?: FISCAL| PARTICULAR)? (?:DE )?(?:EDUCACION (?:GENERAL )?BASICA|EGB)"
                   r"|CECIB DE EDUCACION (?:GENERAL )?BASICA"
                   r"|CENTRO EDUCATIVO COMUNITARIO INTERCULTURAL BILINGUE DE EDUCACION (?:GENERAL )?BASICA)\b")
BACHILLERATO = re.compile(r"^(?:COLEGIO DE BACHILLERATO"
                          r"|CENTRO EDUCATIVO COMUNITARIO INTERCULTURAL BILINGUE DE BACHILLERATO)\b")
EARLY = re.compile(r"^(?:CENTRO DE EDUCACION INICIAL|CENTRO DE DESARROLLO INFANTIL"
                   r"|CENTRO DE EDUCACION INFANTIL FAMILIAR COMUNITARIA)\b")


def fetch(refresh: bool) -> None:
    for offset in OFFSETS:
        target = raw_dir(META) / f"instituciones-2021-10-20-{offset}.json"
        cached = target.exists() and not refresh
        fetch_file(page_url(offset), target, refresh=refresh)
        if not cached:
            sleep(0.35)


def build(log: DropLog) -> dict:
    source = META["source"]
    directory = raw_dir(META)
    crosswalk = load_crosswalk(source)
    rows = []
    seen = set()
    unmapped = Counter()

    for offset in OFFSETS:
        data = json.loads((directory / f"instituciones-2021-10-20-{offset}.json").read_text())
        assert data["spatialReference"]["wkid"] == 4326
        assert bool(data.get("exceededTransferLimit")) == (offset != OFFSETS[-1]), (
            f"{source}: check query pagination"
        )
        for feature in data["features"]:
            p = feature["attributes"]
            site = (p["cod_amie"] or "").strip()
            if not site or site in seen:
                raise ValueError(f"{source}: blank or repeated AMIE code {site!r}")
            seen.add(site)
            name = p["nom_instit"]
            official = " ".join(unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore")
                                .decode("ascii").upper().split())
            school_type = p["sub_tipo_d"]
            if school_type == "ESPECIALIZADA":
                level = "unknown"
            elif school_type != "ORDINARIA" or EARLY.match(official):
                log.add(source, site, "register_out_of_scope", f"{school_type}|{name}")
                continue
            elif BASIC.match(official):
                level = "primary"  # Básica also includes lower secondary grades.
            elif BACHILLERATO.match(official):
                level = "secondary"
            elif official.startswith("UNIDAD EDUCATIVA "):
                level = "unknown"  # E.g. Inicial + Básica, or Básica + Bachillerato.
            else:
                log.add(source, site, "register_unconfirmed_school_level", name or "")
                continue

            xy = feature.get("geometry") or {}
            lat, lon = xy.get("y"), xy.get("x")
            if (lat is not None and lon is not None and math.isfinite(lat) and math.isfinite(lon)
                    and (lat, lon) != (0, 0)):
                mainland = -5.2 <= lat <= 1.7 and -81.3 <= lon <= -74.8
                galapagos = -1.6 <= lat <= 0.8 and -92.3 <= lon <= -89
                if not (mainland or galapagos):
                    log.add(source, site, "register_coordinates_outside_country", f"{lat},{lon}")
                    continue
            raw = (p["nom_sosten"] or "").strip()
            mapping = crosswalk.get(raw)
            if mapping is None:
                unmapped[raw] += 1
                mapping = {"mgmt_type": "unknown", "group": "unknown"}
            rows.append((source, site, "ECU", lat, lon, level, raw, mapping["mgmt_type"], 2021,
                         name, mapping["group"]))

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} institutions")
    with duckdb.connect() as con:
        con.execute('CREATE TABLE points (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, '
                    'lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, '
                    'name VARCHAR, "group" VARCHAR)')
        con.executemany("INSERT INTO points VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        stats = write_points(con, "points", META, log)
    return {**stats, "n_register_institutions": len(seen)}
