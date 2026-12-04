"""Indonesia: Samarinda education department's primary and lower secondary map layers."""
from __future__ import annotations

import json
import time
from urllib.parse import urlencode

import common
from common import DropLog
from registers import raw_dir
from registers._indonesia import write_schools

ENDPOINT = "https://geoserver-geoportal.samarindakota.go.id/geoserver/ows"
MAP = "https://geoportal.samarindakota.go.id/satu-peta?service_id=116"
BBOX = (116.98, 117.38, -0.70, -0.24)
LAYERS = ("sd", "smp")


def _url(layer: str) -> str:
    query = urlencode({"service": "WFS", "version": "1.0.0", "request": "GetFeature",
                       "typeName": f"SPASIAL_PLANNING_SMD:DISDIK_sekolah_{layer}",
                       "outputFormat": "application/json", "srsName": "EPSG:4326"})
    return f"{ENDPOINT}?{query}"


META = {
    "source": "id_samarinda",
    "country_iso3": "IDN",
    "name": "Sekolah SD and Sekolah SMP",
    "publisher": "Dinas Pendidikan Kota Samarinda via Geoportal Pemerintah Kota Samarinda",
    "url": MAP,
    "download_urls": [_url(layer) for layer in LAYERS],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "Samarinda City, East Kalimantan; primary and lower secondary schools",
    "notes": (f"Undocumented endpoint: {ENDPOINT} (WFS GetFeature for the public map layers "
              "SPASIAL_PLANNING_SMD:DISDIK_sekolah_sd and SPASIAL_PLANNING_SMD:DISDIK_sekolah_smp). "
              "The November 2026 layers give sector and geometry, without NPSN or funding information."),
}


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    for layer in LAYERS:
        path = directory / f"samarinda-{layer}-2026.geojson"
        if refresh or not path.exists():
            time.sleep(1)
        common.fetch(_url(layer), path, refresh=refresh, tries=1, timeout=60,
                     note="Samarinda school map, November 2026 release")


def _schools():
    for layer in LAYERS:
        data = json.loads((raw_dir(META) / f"samarinda-{layer}-2026.geojson").read_bytes())
        for feature in data["features"]:
            row = feature["properties"]
            lon, lat = feature["geometry"]["coordinates"] if feature["geometry"] else (None, None)
            sid = feature["id"]
            yield sid, sid, row["namobj"].strip(), row["pendidikan"], row["sekolah"], lat, lon


def build(log: DropLog) -> dict:
    return write_schools(META, _schools(), BBOX, log)
