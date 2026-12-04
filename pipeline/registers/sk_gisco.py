"""Slovak RIS school locations from Eurostat GISCO, with CVTI founder codes."""
from collections import defaultdict

import common
from common import DropLog
from registers import _gisco, raw_dir
from registers.sk_cvti import FILES, URLS, _read_xls_rows

DIRECTORIES = {key: url for key, url in URLS.items() if key != "bounds"}
META = {
    "source": "sk_gisco",
    "country_iso3": "SVK",
    "name": "RIS school sites (Eurostat GISCO and CVTI SR)",
    "publisher": "Slovak Ministry of Education via Eurostat GISCO; CVTI SR",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("SK", 2026), *DIRECTORIES.values()],
    "licence": "CC BY 4.0 (Ministry RIS release); CVTI SR directories, no separate licence stated",
    "licence_url": "https://data.slovensko.sk/datasety/437907ab-fa48-4a28-a0ba-e8d9df5c4146",
    "reference_year": 2026,
    "notes": ("The Ministry identifies RIS as the source of its CC BY register release. GISCO's binary "
              "public_private is refined with CVTI founder codes joined by EDUID. Private facilities without "
              "an unambiguous founder retain unspecified funding. Explicit preschool facility types override "
              "GISCO's incorrect ISCED levels for special kindergartens."),
}

BBOX = (16.8, 22.6, 47.7, 49.7)


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)
    for key, url in DIRECTORIES.items():
        common.fetch(url, raw_dir(META) / FILES[key], refresh=refresh)


def _founders():
    founders = defaultdict(set)
    for key in DIRECTORIES:
        rows = iter(_read_xls_rows((raw_dir(META) / FILES[key]).read_bytes()))
        header = next(row for row in rows if {"eduid", "zriadz"} <= set(row))
        id_col, founder_col = header.index("eduid"), header.index("zriadz")
        for row in rows:
            sid = row[id_col].strip()
            if sid.isdecimal() and row[founder_col].strip():
                founders[sid].add(row[founder_col].strip())
    return founders


def _management(row, raw, founders):
    founder_codes = founders.get(row["id"].removeprefix("SK_"), set())
    if len(founder_codes) == 1:
        founder, = founder_codes
        return f"{raw}|{founder}"
    return raw


def _exclude(row):
    kind = row["facility_type"].strip()
    if kind.startswith(("MŠ ", "ŠMŠ ", "ŠPECIÁLNA MATERSKÁ ", "ŠPEC.MATERSKÁ ")):
        return "register_out_of_scope", kind
    return None


def _site_key(row):
    name = (row["site_name"] or row["name"]).casefold()
    # Forms explicitly named as organizational sections of the same parent can
    # be combined when they also agree on address, geocode and management.
    return name.split("ako organizačná zložka ", 1)[-1].strip()


def build(log: DropLog) -> dict:
    founders = _founders()
    return _gisco.build(
        META, BBOX, log, exclude=_exclude, site_key=_site_key,
        management=lambda row, raw: _management(row, raw, founders),
    )
