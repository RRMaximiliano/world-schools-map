"""Canada: Statistics Canada's Open Database of Educational Facilities (ODEF v2.1), for the provinces and territories
ca_provinces does not cover.

ODEF combines the provinces' and territories' own school lists (collected between November 2021 and February 2022,
most describing 2020/21) with Employment and Social Development Canada's list of post-secondary institutions, and
geocodes them. This module keeps the provincial and territorial records of Alberta, Saskatchewan, Manitoba, New
Brunswick, Nova Scotia, Prince Edward Island, Newfoundland and Labrador, Yukon, the Northwest Territories and
Nunavut. British Columbia, Ontario and Québec come from ca_provinces, which has newer files, so their ODEF rows are
skipped (register_province_in_ca_provinces).

Scope. ESDC records (universities, colleges, private career institutions) are dropped as post-secondary. Of the
provincial records, those whose ISCED flags say they teach none of ISCED 1, 2 or 3 (pre-primary or post-secondary
only) are dropped; records with unknown flags ('..') are kept with level unknown. Facility types that are not
schools in the sense used here are dropped: Alberta 'ECS Private Operator' (early childhood services), 'Federal Jail',
New Brunswick 'External Service Facility'. Manitoba's 'EVENING, SUMMER & VIRTUAL SCHOOLS' authority is dropped as
continuing education. Level: ISCED 1 -> primary; ISCED 2 or 3 -> secondary; both -> multiple.

Public or private (pipeline/crosswalks/ca_statcan.csv). mgmt_type_raw is '<province>|<key>'. In Alberta, Nova Scotia,
New Brunswick and Prince Edward Island the key is ODEF's Facility_Type. Elsewhere Facility_Type is empty ('..') and
the key is the school authority: Manitoba and Newfoundland and Labrador name their independent and private groups
(INDEPENDENT SCHOOLS, NON-FUNDED SCHOOLS, the two Catholic school bodies, 'District 803 - Private'), and every other
authority there is a public school division or district (key 'public school division'); Saskatchewan's list is the
Active List of School Division Schools and the territories' lists are their public school directories, so their key
is 'school division list'. Catholic separate divisions (Alberta Separate, Saskatchewan RCSSD) are public, as in
ca_provinces for Ontario; First Nations schools are public, as in the OpenStreetMap crosswalk; Alberta charter schools
are publicly funded and counted as public.
"""
from __future__ import annotations

import csv
import io
import zipfile

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = "https://www150.statcan.gc.ca/n1/pub/37-26-0001/2022001/ODEF_v2.1.zip"
ZIP = "ODEF_v2.1.zip"
MEMBER = "ODEF_v2.1_EN/ODEF_v2_1.csv"

META = {
    "source": "ca_statcan",
    "country_iso3": "CAN",
    "name": "Open Database of Educational Facilities (ODEF) v2.1, ten provinces and territories",
    "publisher": "Statistics Canada, from the provincial and territorial ministries' school lists",
    "url": "https://www150.statcan.gc.ca/n1/pub/37-26-0001/372600012022001-eng.htm",
    "download_urls": [URL],
    "licence": "Open Government Licence – Canada",
    "licence_url": "https://open.canada.ca/en/open-government-licence-canada",
    "reference_year": 2021,
    "coverage": ("Alberta, Saskatchewan, Manitoba, New Brunswick, Nova Scotia, Prince Edward Island, Newfoundland and "
                 "Labrador, Yukon, Northwest Territories and Nunavut"),
    "notes": ("Statistics Canada's geocoded compilation of the provincial and territorial school lists (collected "
              "2021-22, mostly describing 2020/21) for the ten jurisdictions ca_provinces lacks; about a third of "
              "the Prairie, Newfoundland and territorial records have no coordinates and are dropped. Post-secondary, "
              "early-childhood, jail and continuing-education records are dropped."),
}

COVERED_ELSEWHERE = {"BC", "ON", "QC"}
BBOX = (-141.1, -52.5, 41.6, 83.2)
TYPE_KEY = {"AB", "NS", "NB", "PE"}                       # key = Facility_Type
OUT_TYPES = {"ECS Private Operator": "early childhood services operator (pre-primary)",
             "Federal Jail": "federal correctional facility", "External Service Facility": "not a school"}
MB_NAMED = {"INDEPENDENT SCHOOLS", "NON-FUNDED SCHOOLS", "FIRST NATIONS SCHOOLS", "ARCH. OF WINNIPEG CATHOLIC SCHOOLS",
            "CATHOLIC SCHOOLS COMMISSION", "INSTITUTIONAL SCHOOLS"}
MB_OUT = {"EVENING, SUMMER & VIRTUAL SCHOOLS": "evening, summer and virtual schools (continuing education)"}
NL_NAMED = {"District 803 - Private", "District 804 - Native"}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / ZIP, refresh=refresh, note="Statistics Canada ODEF v2.1 (CSV, metadata, sources)")


def _key(pt: str, ftype: str, auth: str) -> str:
    if pt in TYPE_KEY:
        return ftype or "(blank)"
    if pt == "MB":
        return auth if auth in MB_NAMED else "public school division"
    if pt == "NL":
        return auth if auth in NL_NAMED else "public school division"
    return "school division list"            # SK, NT, NU, YT


def _num(s: str):
    try:
        return float(s)
    except ValueError:
        return None


def build(log: DropLog) -> dict:
    src = META["source"]
    with zipfile.ZipFile(raw_dir(META) / ZIP) as z:
        text = z.read(MEMBER).decode("cp1252")
    rows = sorted(csv.DictReader(io.StringIO(text)), key=lambda r: r["Index"])
    assert len({r["Index"] for r in rows}) == len(rows), f"{src}: Index is not unique"
    lon0, lon1, lat0, lat1 = BBOX
    out, n_elsewhere = [], 0
    for r in rows:
        sid, pt = r["Index"], r["Prov_Terr"]
        ftype, auth = r["Facility_Type"].strip(), r["Authority_Name"].strip()
        if pt in COVERED_ELSEWHERE:
            n_elsewhere += 1
            log.add(src, sid, "register_province_in_ca_provinces", pt)
            continue
        if r["Provider"].startswith("Employment and Social Development"):
            log.add(src, sid, "register_out_of_scope", f"ESDC post-secondary list; {ftype}")
            continue
        if ftype in OUT_TYPES:
            log.add(src, sid, "register_out_of_scope", OUT_TYPES[ftype])
            continue
        if pt == "MB" and auth in MB_OUT:
            log.add(src, sid, "register_out_of_scope", MB_OUT[auth])
            continue
        p, s2, s3 = r["ISCED1"], r["ISCED2"], r["ISCED3"]
        if p == s2 == s3 == "0":
            log.add(src, sid, "register_out_of_scope",
                    f"no ISCED 1-3 (ISCED020={r['ISCED020']}, ISCED4Plus={r['ISCED4Plus']}); {ftype or auth}")
            continue
        pri, sec = p == "1", "1" in (s2, s3)
        level = "multiple" if pri and sec else "primary" if pri else "secondary" if sec else "unknown"
        lat, lon = _num(r["Latitude"]), _num(r["Longitude"])
        if lat is not None and lon is not None and not (lat0 <= lat <= lat1 and lon0 <= lon <= lon1):
            log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
            continue
        out.append((sid, lat, lon, level, f"{pt}|{_key(pt, ftype, auth)}", r["Facility_Name"].strip()))

    xw = load_crosswalk(src)
    for value in sorted({o[4] for o in out} - set(xw)):
        log.add(src, value, "register_unmapped_management_value_flag", f"{sum(o[4] == value for o in out)} schools")
    unk = {"mgmt_type": "unknown", "group": "unknown"}
    con = duckdb.connect()
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
        level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(src, o[0], META["country_iso3"], o[1], o[2], o[3], o[4], xw.get(o[4], unk)["mgmt_type"],
                      META["reference_year"], o[5], xw.get(o[4], unk)["group"]) for o in out])
    stats = write_points(con, "reg", META, log)
    stats["n_rows_in_ca_provinces_jurisdictions"] = n_elsewhere
    stats["by_province"] = dict(con.execute("SELECT split_part(mgmt_type_raw, '|', 1), count(*) FROM _ok GROUP BY 1 ORDER BY 1").fetchall())
    con.close()
    return stats
