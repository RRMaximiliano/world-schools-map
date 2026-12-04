"""Libyan Ministry of Education and REACH 2012 Nationwide School Assessment."""
from collections import defaultdict

import openpyxl

import common
from registers import raw_dir
from registers._point_rows import build_points

URL = (
    "https://data.humdata.org/dataset/31affabf-b8e9-4716-9cb6-2b469ac861ff/resource/"
    "7ee0ee91-540f-49c7-b26c-fd308a1256c4/download/"
    "reach_lby_nationalschoolsassessment_complete_db_reliable__not_reliable_18oct2012.xlsx"
)
FILE = "reach-schools-2012.xlsx"
META = {
    "source": "ly_moe",
    "country_iso3": "LBY",
    "name": "Libya Nationwide School Assessment 2012",
    "publisher": "Libyan Ministry of Education, UNICEF and REACH via HDX",
    "url": "https://data.humdata.org/dataset/reach-libya-national-schools-assessment-2012",
    "download_urls": [URL],
    "licence": "CC BY 3.0 IGO",
    "licence_url": "https://creativecommons.org/licenses/by/3.0/igo/",
    "reference_year": 2012,
    "coverage": "schools with reliable coordinates in the 2012 assessment",
    "notes": ("The HDX copy of the joint national assessment carries coordinates under transposed headings. "
              "The report’s Annex IV lists public then private under the workbook’s QI_iSchoolPuplic question. "
              "Rows that the assessment labels unreliable are dropped, as in the published report."),
}
BBOX = (9.2, 25.7, 19.4, 33.3)


def fetch(refresh):
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note=META["name"])


def build(log):
    sites = defaultdict(list)
    workbook = openpyxl.load_workbook(raw_dir(META) / FILE, read_only=True, data_only=True)
    try:
        records = workbook["Sheet1"].iter_rows(max_col=365, values_only=True)
        columns = next(records)
        assert columns[16:18] == ("QII_5Longitude", "QII_6Latitude") and columns[-1] == "RELIABLE"
        for row in records:
            sid = str(row[0])
            if row[-1] != "Reliable":
                log.add(META["source"], sid, "register_unreliable_assessment", str(row[-1]))
                continue
            primary = bool(row[26])
            secondary = any(row[i] not in (None, "", 0, "0") for i in (27, 29, 30, 31, 288, 289, 290))
            special = bool(row[28])
            if primary and secondary:
                level = "multiple"
            elif primary:
                level = "primary"
            elif secondary:
                level = "secondary"
            elif special:
                level = "unknown"
            else:
                log.add(META["source"], sid, "register_out_of_scope", "no primary, secondary or special level")
                continue

            # The field labelled Longitude contains latitude, including for Ajdabiya and Benghazi.
            lat, lon = row[16:18]
            name = " ".join(str(row[1] or row[6] or "").split())
            key = (row[12], row[13], name.casefold(), lat, lon) if name and lat and lon else (sid,)
            sites[key].append((sid, name, level, str(row[10]), lat, lon))
    finally:
        workbook.close()
    return build_points(_site_rows(sites, log), META, BBOX, log)


def _site_rows(sites, log):
    for entries in sites.values():
        sid, name, level, management, lat, lon = entries[0]
        levels = {r[2] for r in entries} - {"unknown"}
        if len(levels) > 1:
            level = "multiple"
        elif levels:
            level = next(iter(levels))
        if len({r[3] for r in entries}) > 1:
            management = "conflicting QI_iSchoolPuplic"
        for other, *_ in entries[1:]:
            log.add(META["source"], other, "register_collapsed_to_site", sid)
        yield sid, name, level, management, lat, lon
