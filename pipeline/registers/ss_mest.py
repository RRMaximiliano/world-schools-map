"""School locations from the 2015 South Sudan Schools' Attendance Monitoring System."""
from collections import defaultdict

import openpyxl

import common
from registers import raw_dir
from registers._point_rows import build_points

URL = (
    "https://data.humdata.org/dataset/811c4282-2223-4fc9-9b40-43223c4e3c3e/resource/"
    "7cd16811-0d41-480f-8aec-d75e837cb1d3/download/south-sudan-schools-and-enrolment-data-2015-sssams.xlsx"
)
FILE = "sssams-2015.xlsx"
META = {
    "source": "ss_mest",
    "country_iso3": "SSD",
    "name": "South Sudan Schools and Enrolment Data 2015 (SSSAMS)",
    "publisher": "Ministry of Education, Science and Technology / Girls’ Education South Sudan via HDX",
    "url": "https://data.humdata.org/dataset/south-sudan-schools-and-enrolment-data-2015-sssams",
    "download_urls": [URL],
    "licence": "Public Domain / No restrictions",
    "licence_url": None,
    "reference_year": 2015,
    "coverage": "schools with distinct coordinates in the 2015 survey",
    "notes": ("HDX copy of the Ministry system's historical point inventory. Managed records government, "
              "community, religious and private operators. The source uses payam or county averages "
              "for some schools, so coordinate pairs shared by different school names are dropped. "
              "Schools missing management remain unknown."),
}
BBOX = (23.3, 36.2, 3.2, 12.5)
LEVELS = {"PRI": "primary", "SEC": "secondary"}


def fetch(refresh):
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note=META["name"])


def build(log):
    sites = defaultdict(list)
    workbook = openpyxl.load_workbook(raw_dir(META) / FILE, read_only=True, data_only=True)
    try:
        records = workbook["South Sudan Schools Enrollment "].iter_rows(max_col=24, values_only=True)
        header = next(records)
        assert header[:3] == ("Reference", "Name", "Type") and header[22:24] == ("Managed", "Status")
        for row in records:
            sid, name, school_type = row[:3]
            if row[6] == 1 or row[23] == "Closed":
                log.add(META["source"], sid, "register_inactive", "Closed")
                continue
            if school_type not in LEVELS:
                log.add(META["source"], sid, "register_out_of_scope", str(school_type))
                continue
            name = " ".join((name or "").split())
            lat, lon = row[14:16]
            key = (lat, lon) if lat and lon else (sid,)
            raw_management = str(row[22]).strip() if row[22] is not None else ""
            sites[key].append((str(sid), name, LEVELS[school_type], raw_management, lat, lon))
    finally:
        workbook.close()

    def rows():
        for entries in sites.values():
            if len({entry[1].casefold() for entry in entries}) > 1:
                for sid, _, _, _, lat, lon in entries:
                    log.add(META["source"], sid, "register_shared_coordinates_unverified", f"{lat},{lon}")
                continue
            sid, name, level, management, lat, lon = entries[0]
            if len({entry[2] for entry in entries}) > 1:
                level = "multiple"
            sectors = {entry[3] for entry in entries} - {"", "0"}
            if len(sectors) > 1:
                management = "conflicting Managed"
            elif sectors:
                management = next(iter(sectors))
            for other, *_ in entries[1:]:
                log.add(META["source"], other, "register_collapsed_to_site", sid)
            yield sid, name, level, management, lat, lon

    return build_points(rows(), META, BBOX, log)
