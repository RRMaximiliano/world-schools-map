"""Indonesia: Banjarmasin City primary school WFS layer."""
from __future__ import annotations

import json
from urllib.parse import urlencode

import common
from common import DropLog
from registers import raw_dir
from registers._indonesia import write_schools

ENDPOINT = "https://geoportal.banjarmasinkota.go.id/geoserver/ows"
LAYER = "DISDIK:Sekolah_Dasar_Kota_Banjarmasin_PT_10K"
URL = f"{ENDPOINT}?" + urlencode({
    "service": "WFS",
    "version": "1.0.0",
    "request": "GetFeature",
    "typeName": LAYER,
    "outputFormat": "application/json",
    "srsName": "EPSG:4326",
})
FILE = "banjarmasin-sd-2025.geojson"
BBOX = (114.50, 114.70, -3.40, -3.22)

META = {
    "source": "id_banjarmasin",
    "country_iso3": "IDN",
    "name": "Sekolah Dasar Kota Banjarmasin 2025",
    "publisher": "Dinas Pendidikan Kota Banjarmasin via Geoportal Kota Banjarmasin",
    "url": "https://geoportal.banjarmasinkota.go.id/",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2025,
    "coverage": "primary schools (SD) in Banjarmasin City, South Kalimantan",
    "notes": (f"Official GeoServer WFS layer {LAYER} on Geoportal Kota Banjarmasin "
              "(DINAS PENDIDIKAN KOTA BANJARMASIN TAHUN 2025). Supplies NPSN, Negeri/Swasta sector "
              "and WGS84 coordinates for primary schools only; no funding or activity field."),
}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=2, timeout=60,
                 note="Banjarmasin Geoportal SD WFS layer, 2025")


def _schools():
    data = json.loads((raw_dir(META) / FILE).read_bytes())
    for idx, feat in enumerate(data["features"], start=1):
        p = feat["properties"]
        geom = feat.get("geometry") or {}
        coords = geom.get("coordinates") or (None, None)
        lon, lat = coords[0], coords[1]
        npsn = str(p.get("NPSN") or "").strip()
        yield (
            npsn or f"feature:{idx}",
            npsn,
            " ".join((p.get("NAMOBJ") or "").split()),
            (p.get("BENTUK_PEN") or "").strip(),
            (p.get("REMARK") or "").strip(),
            lat,
            lon,
        )


def build(log: DropLog) -> dict:
    return write_schools(META, _schools(), BBOX, log)
