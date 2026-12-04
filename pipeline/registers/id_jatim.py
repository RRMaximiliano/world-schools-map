"""Indonesia: East Java's education geoportal points for secondary and special schools."""
from __future__ import annotations

import json

import common
from common import DropLog
from registers import raw_dir
from registers._indonesia import write_schools

URL = "https://dapodikjatim.online/gis/data/pendidikan_PT.geojson"
FILE = "pendidikan-pt-2026.geojson"
BBOX = (110.85, 116.36, -8.90, -4.90)
META = {
    "source": "id_jatim",
    "country_iso3": "IDN",
    "name": "Pendidikan_PT Jawa Timur, edition 1.0",
    "publisher": "Dinas Pendidikan Provinsi Jawa Timur",
    "url": "https://dapodikjatim.online/gis/",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "upper secondary schools in East Java",
    "notes": ("The site (dapodikjatim.online, not a go.id domain) presents itself as the East Java education office's geoportal; spot checks agree with the national school directory. The geoportal's published September 2026 Dapodik layer identifies the provincial education "
              "department as publisher. Its metadata gives regional planning accuracy of 1:50,000 and "
              "excludes cadastral use. The layer supplies school management but no funding or operating status."),
}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=1, timeout=60,
                 note="Pendidikan_PT Jawa Timur, September 2026 edition")


def _schools():
    data = json.loads((raw_dir(META) / FILE).read_bytes())
    for feature in data["features"]:
        row = feature["properties"]
        lon, lat = feature["geometry"]["coordinates"]
        npsn = row["REMARK"]
        yield (npsn or f"OBJECTID:{row['OBJECTID']}", npsn, row["NAMOBJ"].strip(), row["KATPND"], row["STSPND"],
               lat, lon)


def build(log: DropLog) -> dict:
    return write_schools(META, _schools(), BBOX, log)
