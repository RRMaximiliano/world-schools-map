"""DR Congo: school locations from the education ministry's EPST GPS map."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from html.parser import HTMLParser
import json
from math import isfinite
from pathlib import Path
import re
import time
import unicodedata
from urllib.parse import urlencode

import common
from common import DropLog
from registers import raw_dir
from registers._point_rows import build_points, coordinate

MAP = "https://www.secoperdc.com/carto2/index2.php"
GPS = "https://www.secoperdc.com/carto2/zua_ecole_gps.php"
SNAPSHOT = "2026-12-03"
REQUEST_LIMIT = 1000

META = {
    "source": "cd_epst",
    "country_iso3": "COD",
    "name": "EPST GPS — Cartographie des écoles",
    "publisher": "DINACOPE / Ministère de l’Éducation Nationale et Nouvelle Citoyenneté, DRC",
    "url": MAP,
    "download_urls": [MAP, GPS],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "Schools with usable coordinates on the DINACOPE map across DR Congo",
    "notes": (f"Undocumented endpoint: GET {GPS}?p=<antenne> (836 requests), discovered from the public map "
              f"at {MAP} (1 request) and its GET ?p2=<province> antenne selectors (60 requests, 897 total). "
              f"Snapshot retrieved {SNAPSHOT}. The GPS payload identifies the public or private sector. "
              "Managing network and private funding are unspecified."),
}

BBOX = (12.1, 31.4, -13.5, 5.5)
PLACEHOLDER_NAMES = 5
GPS_FIELDS = {"esecope", "lat", "long", "lib", "lib2", "categorie"}
PHP_NO_RECORDS = re.compile(
    r"<br />\s*<b>Warning</b>:\s*Undefined variable \$bien in <b>[^<]*/zua_ecole_gps\.php</b> "
    r"on line <b>\d+</b><br />\s*null"
)
PRIMARY = re.compile(r"\b(?:PRIMAIRE|PRIM|E P)\b")
SECONDARY = re.compile(r"\b(?:SECONDAIRE|SECOND|SEC)\b")
PRESCHOOL = re.compile(r"\b(?:MATERNELLES?|MATERNEL|PRE ?SCOLAIRE|CRECHE|GARDERIE|KINDERGARTEN|JARDIN D ENFANTS?)\b")
PRIMARY_LABEL = re.compile(r"^(?:E\s*P)(?:\s|$|\d)")
SECONDARY_LABEL = re.compile(
    r"^(?:INSTITUT|INSTISTUT|INSTTIUT|INSITUT|INTITUT|INST\d*|INT TECH|LYCEE|COLLEGE|COOLEGE|ATHENEE|ECOLE NORMALE|"
    r"PETIT SEMINAIRE|I\s*T\s*(?:AV|EL|[ACIMPSV])|L T P)\b"
)
PRESCHOOL_LABEL = re.compile(r"^(?:E\s*M(?:\s*A)?(?:\s|$|\d)|(?:ECOLE )?MAT\b)")
PRESCHOOL_SUFFIX = re.compile(r"[/(-]\s*MAT\.?\s*\)?$", re.I)
OUT_OF_SCOPE = re.compile(
    r"^(?:BUREAUX?|POOL (?:INSP|INSPECTION)|(?:SOUS )?DIVISION|DIRECTION PROVINCIALE|"
    r"INSPECTION (?:PRINCIPALE|PROVINCIALE)|COORD(?:INATION)?|ANTENNE (?:SECOPE|DINACOPE|SERNIE)|"
    r"UNIVERSITE|FACULTE|INST(?:ITUT)? (?:SUPERIEUR|UNIVERSITAIRE)|CENTRE D ALPHABETISATION|"
    r"CENTRE (?:DE )?RAT{1,2}RA(?:PA){1,2}GE|(?:CENTRE D )?EDUCATION NON FORMELLE|ECOLE D ADULTES)\b"
)
CONSULAR_SCHOOL = re.compile(r"\b(?:CONSULAIRE|C S Z DE BUJUMBURA)\b")
FOREIGN_CONSULAR_CITY = re.compile(r"\b(?:BUJUMBURA|CABINDA|GITEGA|KIGOMA|RUMONGE)\b")
INACTIVE = re.compile(r"^(?:INACTIF|INACTIVE|FERMEE?|NON FONCTIONNEL(?:LE)?)$")
LEVEL_ANNOTATION = re.compile(r"\s*[/(-]\s*(?:PRIMAIRE|PRIM\.?|SECONDAIRE|SEC\.?)\s*\)?\s*$", re.I)


class _Selector(HTMLParser):
    def __init__(self, select_id: str):
        super().__init__()
        self.select_id = select_id
        self.found = False
        self.inside = False
        self.codes: set[str] = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "select":
            self.inside = attrs.get("id") == self.select_id
            self.found |= self.inside
        elif self.inside and tag == "option":
            code = (attrs.get("value") or "").strip()
            if code:
                if not (code.isascii() and code.isdecimal()):
                    raise ValueError(f"Invalid EPST GPS {self.select_id} code: {code!r}")
                self.codes.add(code)

    def handle_endtag(self, tag):
        if tag == "select":
            self.inside = False


def _codes(path: Path, select_id: str) -> list[str]:
    parser = _Selector(select_id)
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()
    if not parser.found:
        raise ValueError(f"{path.name}: missing EPST GPS {select_id}")
    return sorted(parser.codes)


def _province_path(directory: Path, province: str) -> Path:
    return directory / f"{SNAPSHOT}-province-{province}.html"


def _antenne_path(directory: Path, antenne: str) -> Path:
    return directory / f"{SNAPSHOT}-antenne-{antenne}.json"


def _province_codes(directory: Path) -> list[str]:
    provinces = _codes(directory / f"{SNAPSHOT}-index2.html", "provinceSelect")
    if not provinces or 1 + len(provinces) > REQUEST_LIMIT:
        raise ValueError(f"Unexpected number of EPST GPS education provinces: {len(provinces)}")
    return provinces


def _antenne_codes(directory: Path, provinces: list[str]) -> dict[str, list[str]]:
    return {province: _codes(_province_path(directory, province), "territoireSelect")
            for province in provinces}


def _gps_records(path: Path) -> list[dict]:
    body = path.read_text(encoding="utf-8").strip()
    # The endpoint emits this PHP warning followed by null when its result is empty.
    if body == "null" or PHP_NO_RECORDS.fullmatch(body):
        return []
    payload = json.loads(body)
    if not isinstance(payload, list) or any(not isinstance(record, dict) or not GPS_FIELDS <= record.keys()
                                            for record in payload):
        raise ValueError(f"{path.name}: unexpected EPST GPS response")
    return payload


def fetch(refresh: bool) -> None:
    # This is a dated snapshot. A new vintage needs a new SNAPSHOT and a coverage check.
    directory = raw_dir(META)
    last_request = None

    def download(url: str, path: Path, note: str) -> None:
        nonlocal last_request
        if path.exists():
            return
        if last_request is not None:
            time.sleep(max(0, 2 - (time.monotonic() - last_request)))
        # Propagate the first failure, including any 403 or 429, without a retry.
        common.fetch(url, path, tries=1, timeout=60, note=note)
        last_request = time.monotonic()

    download(MAP, directory / f"{SNAPSHOT}-index2.html", "DINACOPE public map and education-province selectors")
    provinces = _province_codes(directory)
    for province in provinces:
        download(f"{MAP}?{urlencode({'p2': province})}", _province_path(directory, province),
                 f"EPST GPS antenne selector for education province {province}")

    by_province = _antenne_codes(directory, provinces)
    antennes = sorted({antenne for codes in by_province.values() for antenne in codes})
    requests = 1 + len(provinces) + len(antennes)
    if not antennes or requests > REQUEST_LIMIT:
        raise ValueError(f"Unexpected EPST GPS snapshot size: {len(antennes)} antennes, {requests} requests")
    for antenne in antennes:
        path = _antenne_path(directory, antenne)
        download(f"{GPS}?{urlencode({'p': antenne})}", path,
                 f"EPST GPS school records for antenne {antenne}")
        _gps_records(path)


def _text(value: object) -> str:
    text = " ".join(str(value if value is not None else "").split())
    return "" if text.casefold() == "null" else text


def _words(value: str) -> str:
    nfd = unicodedata.normalize("NFD", value.upper())
    unaccented = "".join(c for c in nfd if not unicodedata.combining(c))
    return " ".join(re.findall(r"[A-Z0-9]+", unaccented))


def _level(label: str, name: str) -> str | None:
    label_words, name_words = _words(label), _words(name)
    words = f"{label_words} {name_words}".strip()
    primary = PRIMARY_LABEL.match(label_words) or PRIMARY.search(words)
    secondary = SECONDARY.search(words)
    preschool = PRESCHOOL_LABEL.match(label_words) or PRESCHOOL.search(words) or PRESCHOOL_SUFFIX.search(name)
    if primary and secondary:
        return "multiple"
    if primary:
        return "primary"
    if secondary:
        return "secondary"
    if preschool:
        return None
    if SECONDARY_LABEL.match(label_words) or SECONDARY_LABEL.match(name_words):
        return "secondary"
    return "unknown"


@dataclass(frozen=True)
class _School:
    record_id: str
    source_id: str
    name: str
    campus: str
    level: str
    category: str
    lat: float | None
    lon: float | None

    def position(self) -> tuple[float, float] | None:
        if self.lat is None or self.lon is None or not (isfinite(self.lat) and isfinite(self.lon)):
            return None
        west, east, south, north = BBOX
        if south <= self.lat <= north and west <= self.lon <= east:
            return self.lat, self.lon
        return None


def _schools(directory: Path, by_province: dict[str, list[str]], log: DropLog):
    source = META["source"]
    for antenne in sorted({antenne for antennes in by_province.values() for antenne in antennes}):
        records = _gps_records(_antenne_path(directory, antenne))
        if not records:
            log.add(source, antenne, "register_empty_antenne_flag", "The map returned an empty result")
        for idx, record in enumerate(records, 1):
            code = _text(record["esecope"])
            row_code = code or f"row-{idx}"
            source_id = f"{antenne}:{row_code}"
            record_id = f"{source_id}@{idx}"
            category = _text(record["categorie"])
            label, name = _text(record["lib"]), _text(record["lib2"])
            display_name = f"{label} {name}".strip()
            display_words = _words(display_name)

            if not (code or display_name):
                log.add(source, record_id, "register_missing_school_identity", "Missing ESECOPE code, label and name")
                continue
            if category == "BUREAUX" or OUT_OF_SCOPE.match(display_words):
                log.add(source, record_id, "register_out_of_scope", f"{category}: {display_name}")
                continue
            if CONSULAR_SCHOOL.search(display_words) and FOREIGN_CONSULAR_CITY.search(display_words):
                log.add(source, record_id, "register_consular_school_abroad", display_name)
                continue
            if INACTIVE.fullmatch(_words(label)) or INACTIVE.fullmatch(_words(re.split(r"[/(-]", name)[-1])):
                log.add(source, record_id, "register_inactive", display_name)
                continue
            level = _level(label, name)
            if level is None:
                log.add(source, record_id, "register_out_of_scope", f"Pre-primary only: {display_name}")
                continue

            campus = _words(LEVEL_ANNOTATION.sub("", name)) or _words(display_name)
            yield _School(record_id, source_id, display_name, campus, level, category,
                          coordinate(record["lat"]), coordinate(record["long"]))


def _site_rows(schools: list[_School], log: DropLog):
    source = META["source"]
    names_at_point: dict[tuple[float, float], set[str]] = defaultdict(set)
    for school in schools:
        position = school.position()
        if position is not None and school.campus:
            lat, lon = position
            names_at_point[round(lat, 5), round(lon, 5)].add(school.campus)

    sites: dict[tuple[str, tuple[float, float], str], list[_School]] = defaultdict(list)
    for school in schools:
        position = school.position()
        if position is None:
            # Leave missing and out-of-country coordinates to the shared point builder.
            yield school.record_id, school.name, school.level, school.category, school.lat, school.lon
            continue
        lat, lon = position
        names = names_at_point[round(lat, 5), round(lon, 5)]
        if len(names) >= PLACEHOLDER_NAMES:
            log.add(source, school.record_id, "register_reused_coordinates",
                    f"{len(names)} different school names at {lat:.5f},{lon:.5f}")
            continue
        sites[school.category, position, school.campus or school.record_id].append(school)

    for records in sites.values():
        school = min(records, key=lambda r: (r.source_id, r.record_id))
        levels = {r.level for r in records} - {"unknown"}
        level = "multiple" if len(levels) > 1 else next(iter(levels), "unknown")
        for other in records:
            if other != school:
                log.add(source, other.record_id, "register_collapsed_to_site", school.source_id)
        yield school.source_id, school.name, level, school.category, school.lat, school.lon


def build(log: DropLog) -> dict:
    directory = raw_dir(META)
    by_province = _antenne_codes(directory, _province_codes(directory))
    schools = list(_schools(directory, by_province, log))
    return build_points(_site_rows(schools, log), META, BBOX, log)
