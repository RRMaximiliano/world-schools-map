"""Mauritius Ministry of Education primary and secondary school locations."""
import csv

import common
from registers import raw_dir
from registers._point_rows import build_points

ROOT = "https://data.govmu.org/dataset/"
FILES = {
    "primary": (
        "9a354e3e-2eed-4284-94a7-e2af993c5a8a/resource/"
        "7aa9cca2-5480-4d2b-94d0-2c1baeccfc1d/download/list-primary-schools_reworked_2.csv"
    ),
    "secondary": (
        "1fe53bfa-c288-4ecb-9205-0dc5fe643927/resource/"
        "bd54ad9f-2b6b-465f-87dd-9eb896d5873c/download/locations-of-secondary-schools-in-mauritius_0.csv"
    ),
    "outer-primary": (
        "8929783c-1da1-4615-ae7d-ca2f7c1a5be8/resource/"
        "911e69a8-518e-48f8-b364-70d11d48f594/download/dataset.csv"
    ),
}
META = {
    "source": "mu_moet",
    "country_iso3": "MUS",
    "name": "Primary and secondary school locations in Mauritius",
    "publisher": "Mauritius Ministry of Education via opendata Mauritius",
    "url": ROOT + "location-primary-school-mauritius",
    "download_urls": [ROOT + path for path in FILES.values()],
    "licence": "CC BY-SA 4.0",
    "licence_url": "https://creativecommons.org/licenses/by-sa/4.0/",
    "reference_year": 2023,
    "coverage": "main island and Rodrigues; some primary schools lack GPS",
    "notes": ("Primary file uploaded in April 2023. Secondary file uploaded in September 2021 "
              "and uses the Private Secondary Education Authority (PSEA) directory. A separate Ministry "
              "file adds primary schools from Rodrigues with GPS. The Agalega rows lack coordinates. "
              "Adapted from data from the Mauritius Ministry of Education."),
}
BBOX = (56.4, 64.0, -21.0, -10.0)


def fetch(refresh):
    for file_id, path in FILES.items():
        common.fetch(ROOT + path, raw_dir(META) / f"{file_id}.csv", refresh=refresh, note=META["name"])


def build(log):
    def rows():
        for file_id, level, name_key, type_key in (
            ("primary", "primary", "School_Name", "School_Type"),
            ("secondary", "secondary", "Name", "College_Type"),
            ("outer-primary", "primary", "School_Name", "School_Type"),
        ):
            with (raw_dir(META) / f"{file_id}.csv").open(encoding="cp1252", newline="") as file:
                for index, row in enumerate(csv.DictReader(file), 2):
                    yield (f"{file_id}:{index}", row[name_key].strip(), level, row[type_key].strip(),
                           row["Latitude"], row["Longitude"])

    return build_points(rows(), META, BBOX, log)
