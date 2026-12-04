"""Malawi: primary and secondary school EMIS locations from Malawi Ministry of Lands (MWLANDS)."""
from __future__ import annotations

import json
from urllib.parse import urlencode

import common
from common import DropLog
from registers import raw_dir
from registers._point_rows import build_points

PRI_LAYER = "https://services-eu1.arcgis.com/Xtp8ETf4fSR2xAnD/ArcGIS/rest/services/Map_of_Schools_WFL1/FeatureServer/2"
SEC_LAYER = "https://services-eu1.arcgis.com/Xtp8ETf4fSR2xAnD/ArcGIS/rest/services/malawi_sec_shools_WFL1/FeatureServer/0"
PAGE_SIZE = 2000
PRI_OFFSETS = range(0, 6000, PAGE_SIZE)

PRI_URLS = [
    PRI_LAYER + "/query?" + urlencode({
        "where": "1=1",
        "outFields": "FID,EMIS_Numbe,Sch_Nam,PROPRIETOR",
        "outSR": 4326,
        "orderByFields": "FID",
        "resultOffset": offset,
        "resultRecordCount": PAGE_SIZE,
        "f": "geojson",
    })
    for offset in PRI_OFFSETS
]
SEC_URL = SEC_LAYER + "/query?" + urlencode({
    "where": "1=1",
    "outFields": "FID,EMIS_Numbe,School_Nam",
    "outSR": 4326,
    "orderByFields": "FID",
    "resultOffset": 0,
    "resultRecordCount": PAGE_SIZE,
    "f": "geojson",
})

META = {
    "source": "mw_emis",
    "country_iso3": "MWI",
    "name": "Malawi Primary and Secondary Schools (EMIS spatial layers)",
    "publisher": "Malawi Ministry of Lands (MWLANDS) / Ministry of Education EMIS",
    "url": PRI_LAYER,
    "download_urls": PRI_URLS + [SEC_URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2013,
    "coverage": "primary and secondary schools in the MWLANDS EMIS spatial layers",
    "notes": ("Official Malawi Ministry of Lands ArcGIS layers derived from Ministry of Education EMIS school "
              "inventories (not derived from OpenStreetMap). Primary schools (5,982) carry PROPRIETOR "
              "(Public or Private); secondary schools (1,123, 2013 enrolment fields) have no proprietor column "
              "and carry type unknown unless matched to an OpenStreetMap school with a type."),
}

BBOX = (32.6, 36.0, -17.2, -9.3)


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for offset, url in zip(PRI_OFFSETS, PRI_URLS, strict=True):
        common.fetch(url, d / f"mw-primary-{offset}.geojson", refresh=refresh, note="Malawi EMIS primary schools")
    common.fetch(SEC_URL, d / "mw-secondary-0.geojson", refresh=refresh, note="Malawi EMIS secondary schools")


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)

    def rows():
        seen = set()
        for offset in PRI_OFFSETS:
            page = json.loads((d / f"mw-primary-{offset}.geojson").read_text(encoding="utf-8"))
            if offset == PRI_OFFSETS[-1]:
                assert not page.get("properties", {}).get("exceededTransferLimit"), f"{src}: primary query truncated"
            for feat in page["features"]:
                p = feat["properties"]
                sid = f"pri:{p['FID']}"
                name = " ".join(str(p.get("Sch_Nam") or "").split())
                prop = str(p.get("PROPRIETOR") or "").strip() or "Not recorded"
                geom = feat["geometry"]
                lon, lat = geom["coordinates"][:2] if geom else (None, None)
                key = ("primary", name.casefold(), round(lat, 5) if lat is not None else None,
                       round(lon, 5) if lon is not None else None)
                if name and lat is not None and key in seen:
                    log.add(src, sid, "register_collapsed_to_site", name)
                    continue
                seen.add(key)
                yield sid, name, "primary", prop, lat, lon

        sec = json.loads((d / "mw-secondary-0.geojson").read_text(encoding="utf-8"))
        assert not sec.get("properties", {}).get("exceededTransferLimit"), f"{src}: secondary query truncated"
        for feat in sec["features"]:
            p = feat["properties"]
            sid = f"sec:{p['FID']}"
            name = " ".join(str(p.get("School_Nam") or "").split())
            geom = feat["geometry"]
            lon, lat = geom["coordinates"][:2] if geom else (None, None)
            key = ("secondary", name.casefold(), round(lat, 5) if lat is not None else None,
                   round(lon, 5) if lon is not None else None)
            if name and lat is not None and key in seen:
                log.add(src, sid, "register_collapsed_to_site", name)
                continue
            seen.add(key)
            yield sid, name, "secondary", "Not recorded", lat, lon

    return build_points(rows(), META, BBOX, log)
