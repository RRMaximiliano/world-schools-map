"""Indonesia: Ministry of Education school locations shared through OCHA HDX."""
from __future__ import annotations

import re
from collections import defaultdict
from math import isfinite

import duckdb
import pyogrio
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points
from registers.id_big_gasetir import JAVA_BBOX
from registers.id_djps import AREAS, RBI_BORDER_DISTRICTS, _within

LANDING = "https://data.humdata.org/dataset/indonesia-education-facilities"
URL = (
    "https://data.humdata.org/dataset/9f1f1a57-b863-4e19-a0ab-a0e06d91f1d3/resource/"
    "ccb4ed2c-2340-43d0-a99f-729aac77a6d7/download/idn_school_facilities.zip"
)
FILE = "idn-school-facilities-2015.zip"
LAYER = "IDN_school_facilities/IDN_school_facilities.shp"
LEVELS = {
    "Elementary School (SD)": "primary",
    "Junior High School (SMP)": "secondary",
    "Senior High School (SMA)": "secondary",
    "Vocational School (SMK)": "secondary",
}
EAST_JAVA_DISTRICTS = {"Kab. Gresik", "Kab. Sumenep"}
EAST_JAVA_LEVELS = {"Elementary School (SD)", "Junior High School (SMP)"}
REGIONAL_BOUNDS = {
    **AREAS,
    "Maluku Utara": (123.9, 129.7, -2.6, 3.0),
    "Jawa Timur": (110.85, 116.36, -8.90, -4.90),
    "Kepulauan Riau": (105.0, 109.2, 2.0, 4.9),
}
PROVINCE_PREFIX = re.compile(r"^Pro[pv]\.\s*")
RAW_TYPE = "No management field"
META = {
    "source": "id_hdx_moe",
    "country_iso3": "IDN",
    "name": "Indonesia Ministry of Education school facilities, June 2015",
    "publisher": "Indonesia Ministry of Education via OCHA Regional Office for Asia and the Pacific",
    "url": LANDING,
    "download_urls": [URL],
    "licence": "CC BY",
    "licence_url": "https://data.humdata.org/api/3/action/package_show?id=indonesia-education-facilities",
    "reference_year": 2015,
    "coverage": ("SD, SMP, SMA and SMK in North, West and South Sumatra, Bengkulu, Bali outside the BIG Java "
                 "envelope, West and East Nusa Tenggara, Maluku, North Maluku, Anambas and Natuna; "
                 "SD and SMP on the East Java islands outside that envelope"),
    "notes": ("OCHA HDX republishes June 2015 Ministry of Education points under CC BY. The four source "
              "school forms are distinct from DJPS's MI, MTs and MA madrasahs. Existing-register regions are "
              "excluded, with lower grades admitted on outer East Java islands beyond the BIG gazetteer's "
              "Java extent. Anambas and Natuna are east of BIG's Riau–Jambi packet. Districts where that "
              "packet crosses into North or West Sumatra are excluded. The file has no national "
              "school ID, ownership or operating-status field."),
}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=1, timeout=90,
                 note="CC BY June 2015 Ministry of Education school facilities via OCHA HDX")


def _in_scope(province: str, district: str, form: str) -> bool:
    if province == "Jawa Timur":
        return district in EAST_JAVA_DISTRICTS and form in EAST_JAVA_LEVELS
    if province == "Kepulauan Riau":
        return district in {"Kab. Natuna", "Kab. Kepulauan Anambas"}
    return province in REGIONAL_BOUNDS


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)[RAW_TYPE]
    archive = raw_dir(META) / FILE
    metadata, ids, geometry, fields = pyogrio.raw.read(
        f"/vsizip/{archive}/{LAYER}",
        columns=["PROVINCE", "DISTRICT", "SUB-DISTRI", "VILLAGE", "LEVEL", "NAME"],
        return_fids=True,
    )
    if metadata["crs"] != "EPSG:4326" or metadata["geometry_type"] != "Point":
        raise ValueError("Expected WGS84 school points")
    attrs = dict(zip(metadata["fields"], fields, strict=True))
    points = shapely.from_wkb(geometry)
    sites = defaultdict(list)
    for fid, lon, lat, prov, district, subdistrict, village, form, name in zip(
        ids, shapely.get_x(points), shapely.get_y(points), attrs["PROVINCE"], attrs["DISTRICT"],
        attrs["SUB-DISTRI"], attrs["VILLAGE"], attrs["LEVEL"], attrs["NAME"], strict=True
    ):
        sid = f"fid:{fid}"
        province = PROVINCE_PREFIX.sub("", prov or "").strip()
        if form not in LEVELS:
            log.add(source, sid, "register_out_of_scope", str(form))
            continue
        if not _in_scope(province, district, form):
            log.add(source, sid, "register_outside_target_region", f"{province} / {district}")
            continue
        if (district or "").removeprefix("Kab. ").strip().casefold() in RBI_BORDER_DISTRICTS:
            log.add(source, sid, "register_covered_by_local_register", "id_big_rbi")
            continue
        if not (isfinite(lon) and isfinite(lat)) or (lon, lat) == (0, 0):
            log.add(source, sid, "register_invalid_or_missing_coordinates", f"{lat},{lon}")
            continue
        if not _within(lon, lat, REGIONAL_BOUNDS[province]):
            log.add(source, sid, "register_coordinates_outside_country", f"Outside {province}: {lat},{lon}")
            continue
        if _within(lon, lat, JAVA_BBOX):
            log.add(source, sid, "register_covered_by_local_register", "id_big_gasetir")
            continue
        locality = (province, district, subdistrict, village)
        sites[lon, lat].append((int(fid), " ".join((name or "").split()), LEVELS[form], locality))

    rows = []
    for (lon, lat), records in sites.items():
        records.sort(key=lambda record: record[0])
        names = list(dict.fromkeys(record[1] for record in records if record[1]))
        localities = {record[3] for record in records}
        if len(names) >= 3 or len(localities) > 1:
            for fid, _, _, _ in records:
                log.add(source, f"fid:{fid}", "register_placeholder_coordinates", f"{lat},{lon}")
            continue
        sid = f"fid:{records[0][0]}"
        levels = {record[2] for record in records}
        level = levels.pop() if len(levels) == 1 else "multiple"
        for fid, _, _, _ in records[1:]:
            log.add(source, f"fid:{fid}", "register_collapsed_to_site", sid)
        rows.append({"source_id": sid, "name": " / ".join(names) or None, "lat": lat, "lon": lon, "level": level})

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg AS
            SELECT *, ? AS source, ? AS country_iso3, ? AS mgmt_type_raw, ? AS mgmt_type,
                ? AS "group", ?::INTEGER AS year
            FROM (SELECT unnest(?::STRUCT(source_id VARCHAR, name VARCHAR, lat DOUBLE,
                lon DOUBLE, level VARCHAR)[], recursive := true))
        """, [source, META["country_iso3"], RAW_TYPE, crosswalk["mgmt_type"], crosswalk["group"],
              META["reference_year"], rows])
        return write_points(con, "reg", META, log)
