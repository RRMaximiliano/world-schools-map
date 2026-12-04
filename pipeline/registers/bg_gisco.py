"""Bulgarian GISCO school points confirmed in the current Ministry register."""
import json
import time

import shapely

import common
from common import DropLog
from registers import _gisco, raw_dir
from registers._municipal import polygon_index
from registers._point_rows import coordinate
from registers.bg_mon import (
    FILE_BOUNDS, FILE_FTYPE, FILE_MUNI, FILE_REG, LEVEL_BY_DETAIL, MUNI_OVERRIDE, URL_BOUNDS, URL_FTYPE, URL_MUNI,
    URL_REG, _norm_bg,
)

META = {
    "source": "bg_gisco",
    "country_iso3": "BGR",
    "name": "Ministry school locations (Eurostat GISCO and active MON register)",
    "publisher": "Bulgarian Ministry of Education and Science via Eurostat GISCO",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("BG", 2023), URL_REG, URL_MUNI, URL_FTYPE, URL_BOUNDS],
    "licence": "Bulgarian public-sector reuse ordinance Art. 3(2); geoBoundaries Public Domain",
    "licence_url": "https://ruo.mon.bg/kyustendil/files/sites/13/2026/05/NaredbaPovtornoIzpolzvaneNaInformacia.pdf",
    "reference_year": 2019,
    "coverage": "schools whose location matches one active school in the ministry register",
    "notes": ("Undocumented endpoint: public MON JSON POST /data/get/public-register and /data/get/municipality, "
              "as used by bg_mon. GISCO's 2019 data assign ISCED 1 to many kindergartens and secondary schools. "
              "Require an exact normalised name and municipality match to an active Ministry school and use the "
              "Ministry's school type and ownership (financialSchoolType, through the bg_mon classes); GISCO leaves ownership blank."),
}

BBOX = (22.3, 28.7, 41.1, 44.3)
SCHOOL_LEVELS = {"primary": {"1"}, "secondary": {"2"}, "multiple": {"1", "2"}}


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)
    directory = raw_dir(META)
    headers = {"Content-Type": "application/json"}
    common.fetch(URL_REG, directory / FILE_REG, refresh=refresh, method="POST",
                 data=json.dumps({"isRIActive": 1}), headers=headers)
    time.sleep(0.3)
    common.fetch(URL_MUNI, directory / FILE_MUNI, refresh=refresh, method="POST", data="{}", headers=headers)
    common.fetch(URL_FTYPE, directory / FILE_FTYPE, refresh=refresh, method="POST", data="{}", headers=headers)
    common.fetch(URL_BOUNDS, directory / FILE_BOUNDS, refresh=refresh)


def _lookup():
    """Level and ownership for a GISCO row from the one active Ministry school with its name and municipality."""
    directory = raw_dir(META)
    boundaries = json.loads((directory / FILE_BOUNDS).read_text(encoding="utf-8"))
    tree, names = polygon_index(boundaries["features"], "shapeName")
    towns = json.loads((directory / FILE_MUNI).read_text(encoding="utf-8"))["data"]
    municipalities = {int(town["code"]): _norm_bg(town["label"]) for town in towns}
    ftypes = {int(x["code"]): x["label"] for x in json.loads((directory / FILE_FTYPE).read_text(encoding="utf-8"))["data"]}
    institutions = json.loads((directory / FILE_REG).read_text(encoding="utf-8"))["data"]["publicInstitutions"]
    schools = {}
    for school in institutions:
        municipality = school["municipality"]
        kind = school["detailedSchoolType"]
        if not (school["instType"] in (1, 4) and kind in LEVEL_BY_DETAIL
                and school["transformType"] != 4 and municipality != 265):
            continue
        area = municipalities.get(municipality)
        if area:
            key = (_norm_bg(school["name"]), MUNI_OVERRIDE.get(area, area))
            ftype = school.get("financialSchoolType")
            owner = f"{ftype}|{ftypes.get(ftype, '')}" if ftype is not None else ""
            schools[key] = None if key in schools else (LEVEL_BY_DETAIL[kind], owner)

    def match(row):
        lon, lat = coordinate(row["lon"]), coordinate(row["lat"])
        if lon is None or lat is None:
            return None
        indices = tree.query(shapely.Point(lon, lat), predicate="intersects")
        if len(indices) == 1:
            return schools.get((_norm_bg(row["name"]), _norm_bg(names[indices[0]])))
        return None

    def levels_for(row):
        hit = match(row)
        return SCHOOL_LEVELS.get(hit[0], ()) if hit else ()

    def management(row, raw):
        hit = match(row)
        return hit[1] if hit else raw

    return levels_for, management


def build(log: DropLog) -> dict:
    levels_for, management = _lookup()
    return _gisco.build(META, BBOX, log, levels_for=levels_for, management=management)
