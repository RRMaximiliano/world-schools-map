"""Sierra Leone: 2024 MBSSE Annual School Census locations from the Sierra Leone Education OS."""
from __future__ import annotations

from collections import defaultdict
import json
import re
import time
from urllib.parse import urlencode

import common
from common import DropLog
from registers import raw_dir
from registers._point_rows import build_points

API = "https://fabdata-pythondataapi.azurewebsites.net/api/v1/downloadranking"
LEVEL_QUERIES = [
    ("primary", "primary"),
    ("jss", "secondary"),
    ("sss", "secondary"),
]
URLS = [
    API + "?" + urlencode({
        "level": lv,
        "weigthsStringEncoded": "%7B%7D",
        "numberSchools": 20000,
        "district": "Nationwide",
        "dataset": "School_catchment_policy_2024.csv",
        "rankingType": "approvals",
        "filtersStringEncoded": "%7B%7D",
    })
    for lv, _ in LEVEL_QUERIES
]

META = {
    "source": "sl_mbsse",
    "country_iso3": "SLE",
    "name": "Sierra Leone Education OS — 2024 Annual School Census locations",
    "publisher": "Ministry of Basic and Senior Secondary Education (MBSSE), Sierra Leone (via Education OS)",
    "url": "https://sl.education-os.org/",
    "download_urls": URLS,
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2024,
    "coverage": "schools in the 2024 census with distinct coordinates",
    "notes": ("Undocumented endpoint: https://fabdata-pythondataapi.azurewebsites.net/api/v1/downloadranking "
              "(3 GET requests, one per school level: primary, jss, sss; preprimary omitted), backing the "
              "public MBSSE Sierra Leone Education OS catchment map (dataset School_catchment_policy_2024.csv). "
              "Financial Support indicates public subsidy rather than managing body (mission and community "
              "schools may be supported), so all schools carry type unknown unless matched to OpenStreetMap."),
}

BBOX = (-13.4, -10.2, 6.8, 10.1)
TRAILING_CODE = re.compile(r"\s*\(\d{4}-\d-\d+\)\s*$")


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for idx, ((lv, _), url) in enumerate(zip(LEVEL_QUERIES, URLS, strict=True)):
        dest = d / f"asc-2024-{lv}.json"
        existed = dest.exists() and not refresh
        common.fetch(url, dest, refresh=refresh, note=f"Sierra Leone Education OS 2024 ({lv})")
        if not existed and idx < len(LEVEL_QUERIES) - 1:
            time.sleep(1.0)


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)

    raw_records = []
    for lv, std_level in LEVEL_QUERIES:
        payload = json.loads((d / f"asc-2024-{lv}.json").read_text(encoding="utf-8"))
        assert payload.get("statusCode") == 200, f"{src}: bad status for {lv}"
        for item in payload["result"]["data"]:
            sid = str(item.get("idemis code") or "").strip()
            raw_name = str(item.get("School name") or "").strip()
            name = " ".join(TRAILING_CODE.sub("", raw_name).split())
            lat = item.get("geopointlatitude")
            lon = item.get("geopointlongitude")
            raw_records.append((sid, name, std_level, lat, lon))

    by_coord: dict[tuple[float, float], set[str]] = defaultdict(set)
    for _, name, _, lat, lon in raw_records:
        if lat is not None and lon is not None:
            by_coord[(round(float(lat), 5), round(float(lon), 5))].add(name.casefold())

    def rows():
        for sid, name, std_level, lat, lon in raw_records:
            if lat is not None and lon is not None:
                c_key = (round(float(lat), 5), round(float(lon), 5))
                if len(by_coord[c_key]) >= 3:
                    log.add(src, sid, "register_reused_coordinates",
                            f"{len(by_coord[c_key])} distinct names at {float(lat):.5f},{float(lon):.5f}")
                    continue
            yield sid, name, std_level, "Not recorded", lat, lon

    return build_points(rows(), META, BBOX, log)
