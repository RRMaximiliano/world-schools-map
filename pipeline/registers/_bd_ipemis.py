"""DPE's public primary school directory, used by the Bangladesh type-only register."""
from __future__ import annotations

import json
import time
from urllib.parse import urlencode

import common

DIRECTORY = "https://ipemis.dpe.gov.bd/search-school?lang=en_EN"
SCHOOLS = "https://ipemis.dpe.gov.bd/load-lite-school-list"
DISTRICTS = "https://api.ipemis.dpe.gov.bd/api/districts/lite/division/"
PAGE_SIZE = 1000
DIVISIONS = range(1, 9)
MAX_PAGES_PER_DISTRICT = 3


def _read(path):
    return json.loads(path.read_bytes())


def _districts(directory):
    districts = [
        (division, int(row["districtId"]))
        for division in DIVISIONS
        for row in _read(directory / f"districts-{division}.json")["data"]
    ]
    if len(districts) != 64 or len({district for _, district in districts}) != 64:
        raise ValueError("IPEMIS directory did not return 64 distinct districts")
    return sorted(districts)


def _school_pages(directory, fetch_page=None):
    for division, district in _districts(directory):
        total = None
        for page in range(MAX_PAGES_PER_DISTRICT):
            start = page * PAGE_SIZE
            path = directory / f"schools-{district}-{PAGE_SIZE}-{start}.json"
            if fetch_page is not None:
                query = urlencode({"draw": 1, "start": start, "length": PAGE_SIZE, "divisionId": division,
                                   "districtId": district, "lang": "en_EN"})
                fetch_page(f"{SCHOOLS}?{query}", path)
            payload = _read(path)
            if total is None:
                total = payload["recordsTotal"]
            rows = payload["aaData"]
            if (total <= 0 or payload["recordsTotal"] != total or payload["recordsFiltered"] != total
                    or len(rows) != min(PAGE_SIZE, total - start)):
                raise ValueError(f"Incomplete IPEMIS directory for district {district}, offset {start}")
            yield district, start, rows
            if start + PAGE_SIZE >= total:
                break
        else:
            raise ValueError(f"IPEMIS district {district} exceeded the page limit")


def fetch(directory, refresh: bool) -> None:
    last_request = None

    def fetch_page(url, path):
        nonlocal last_request
        if path.exists() and not refresh:
            return
        if last_request is not None:
            time.sleep(max(0, 2 - (time.monotonic() - last_request)))
        last_request = time.monotonic()
        common.fetch(url, path, refresh=refresh, tries=1, timeout=45,
                     note="DPE IPEMIS public primary school directory")

    for division in DIVISIONS:
        fetch_page(f"{DISTRICTS}{division}", directory / f"districts-{division}.json")
    for _ in _school_pages(directory, fetch_page):
        pass


def school_rows(directory):
    for district, start, rows in _school_pages(directory):
        for index, row in enumerate(rows, start=1):
            yield f"ipemis:district:{district}:row:{start + index}", row
