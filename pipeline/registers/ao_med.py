"""Angola: school locations compiled from MED and INE tables (CIMA Foundation, October 2019)."""
from __future__ import annotations

import json
from urllib.parse import urlencode

import common
from common import DropLog
from registers import raw_dir
from registers._point_rows import build_points

LAYER = "https://services3.arcgis.com/pehVxMtgm2zkfRr1/arcgis/rest/services/PN_Escola_Angola/FeatureServer/0"
PAGE_SIZE = 2000
OFFSETS = range(0, 10000, PAGE_SIZE)

URLS = [
    LAYER + "/query?" + urlencode({
        "where": "1=1",
        "outFields": "FID,Sistemas,Tipo,Nome",
        "outSR": 4326,
        "orderByFields": "FID",
        "resultOffset": offset,
        "resultRecordCount": PAGE_SIZE,
        "f": "geojson",
    })
    for offset in OFFSETS
]

META = {
    "source": "ao_med",
    "country_iso3": "AGO",
    "name": "PN Escola Angola — Ensino e educação (MED / INE, October 2019)",
    "publisher": "Ministério da Educação (MED) and INE Angola; spatially compiled by CIMA Foundation, hosted via Universidade de Cabo Verde ArcGIS",
    "url": LAYER,
    "download_urls": URLS,
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2019,
    "coverage": "primary and secondary schools in the 2019 MED/INE spatial inventory",
    "notes": ("Third-party copy: layer 0 of PN_Escola_Angola, compiled from MED and INE Angola Excel tables "
              "by CIMA Foundation (October 2019); layer 1 ('Escola OSM') is not used. No management field is "
              "recorded, so schools carry type unknown unless matched to an OpenStreetMap school with a type. "
              "Pre-primary (Centro Infantil), higher education (Universidade) and adult/non-formal training "
              "centres (Centro de Formação, which includes driving schools) are dropped."),
}

BBOX = (11.4, 24.2, -18.2, -4.3)
LEVELS = {
    "Escola Ensino Primário": "primary",
    "Escola 1º Ciclo": "secondary",
    "Escola 2º Ciclo": "secondary",
}


def fetch(refresh: bool) -> None:
    for offset, url in zip(OFFSETS, URLS, strict=True):
        common.fetch(url, raw_dir(META) / f"med-ine-2019-{offset}.geojson", refresh=refresh, note=META["name"])


def build(log: DropLog) -> dict:
    src = META["source"]

    def rows():
        for offset in OFFSETS:
            page = json.loads((raw_dir(META) / f"med-ine-2019-{offset}.geojson").read_text(encoding="utf-8"))
            if offset == OFFSETS[-1]:
                assert not page.get("properties", {}).get("exceededTransferLimit"), f"{src}: query truncated"
            for feature in page["features"]:
                props = feature["properties"]
                sid = str(props["FID"])
                tipo = (props["Tipo"] or "").strip()
                level = LEVELS.get(tipo)
                if level is None:
                    log.add(src, sid, "register_out_of_scope", f"{props['Sistemas']}/{tipo}")
                    continue
                geom = feature["geometry"]
                lon, lat = geom["coordinates"][:2] if geom else (None, None)
                name = " ".join((props["Nome"] or "").split())
                yield sid, name, level, "Not recorded", lat, lon

    return build_points(rows(), META, BBOX, log)
