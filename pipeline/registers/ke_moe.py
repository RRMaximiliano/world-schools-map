"""Kenya Ministry of Education's geocoded school inventory, distributed by HDX."""
from collections import defaultdict

import openpyxl

import common
from registers import raw_dir
from registers._point_rows import build_points

URL = "https://docs.google.com/spreadsheets/d/1t8S_POnyZnSJWMtgutAdKYnhQXu4L6nS_XKPcryImso/export?format=xlsx"
FILE = "kenya-moe-2010.xlsx"
META = {
    "source": "ke_moe",
    "country_iso3": "KEN",
    "name": "Kenya MOE Schools",
    "publisher": "Kenya Ministry of Education, via HDX",
    "url": "https://data.humdata.org/dataset/kenya-schools",
    "download_urls": [URL],
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2010,
    "coverage": "schools listed in 2010",
    "notes": ("HDX copy of the Ministry's historical inventory. Status supplies the sector. "
              "Sponsor is a separate designation and does not determine operational control."),
}
BBOX = (33.8, 42.1, -5.0, 5.4)
LEVELS = {
    "PRIMARY SCHOOL": "primary", "SECONDARY SCHOOL": "secondary", "SECONDARY SCH": "secondary",
    "SECONDARY": "secondary", "SPECIAL SCHOOL": "unknown", "SPECIAL INSTITUTION": "unknown",
    "SPECIAL UNIT": "unknown",
}


def fetch(refresh):
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note=META["name"])


def build(log):
    sites = defaultdict(list)
    workbook = openpyxl.load_workbook(raw_dir(META) / FILE, read_only=True, data_only=True)
    try:
        rows = workbook["Schools"].iter_rows(max_col=13, values_only=True)
        columns = next(rows)
        for line, row in enumerate(rows, 2):
            if not any(value is not None for value in row):
                continue
            school = dict(zip(columns, row, strict=True))
            sid = str(line)
            level = LEVELS.get(school["Level"])
            if level is None:
                log.add(META["source"], sid, "register_out_of_scope", str(school["Level"]))
                continue
            name = " ".join(str(school["Name"] or "").split())
            lat, lon = school["Latitude"], school["Longitude"]
            key = (name.casefold(), *row[1:7], lat, lon) if name and lat and lon else (sid,)
            sites[key].append((sid, name, level, school["Status"] or "", lat, lon))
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
        sectors = {r[3] for r in entries if r[3]}
        if len(sectors) > 1:
            management = "conflicting Status"
        elif sectors:
            management = next(iter(sectors))
        for other, *_ in entries[1:]:
            log.add(META["source"], other, "register_collapsed_to_site", sid)
        yield sid, name, level, management, lat, lon
