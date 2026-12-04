"""Germany: the 16 Länder school registers as combined by jedeschule.de (Datenschule / Code for Germany).

jedeschule scrapes each Land's school register weekly and publishes one CSV for all of them. We use a dated
snapshot (csv-data/jedeschule-data-YYYY-MM-DD.csv) so the build is reproducible; latest.csv is the same file on the
day it is published. Each row has harmonised columns (school_type, legal_status, provider) plus `raw`, the Land
record as JSON. The harmonised columns are filled differently by each Land, so every rule below is per Land.

Records. The database keeps records the scrapers no longer refresh; most have no coordinates and leave through
write_points. Bavaria is scraped from two sources: the Kultusministerium register (ids BY-<Schulnummer>, with
legal status) and the Schulstandorte geodata layer (ids BY-SCHUL_SCHULSTANDORTE...), which repeats the same
schools without legal status (4,317 of its 4,392 points lie within about 200 m of a KM record). The geodata layer is
dropped as register_duplicate_layer. Baden-Württemberg BW-FB-* records are extra sites of schools (other addresses,
no Dienststellenschlüssel) and are kept.

Scope (school_type, see OUT_OF_SCOPE): dropped are Hochschulen and similar (Hochschule, Fachhochschule, Universität,
Berufsakademie, Studienkolleg), schools of the health professions where the type says so (BY Berufsfachschulen des
Gesundheitswesens, HB Schule des Gesundheitswesens, RP BEA, whose 19 records are all nursing and health schools),
Fachschulen and Fachakademien (post-secondary further training, ISCED 6), administrative and teacher-training bodies
(Schulamt, Schulaufsicht, Studienseminar, ZfsL, Seminar, ministry, ReBUZ, BW administrationForEducation) and other
non-schools (Volkshochschule, Musikschule, Schullandheim, Schülerakademie). Health-profession schools and
Schulkindergärten listed under a general vocational or unspecific type (BW "education", SN/BE Berufsfachschule, NI
Berufsbildende Schule) cannot be told apart without reading names and are kept.

Level from the school type (see _level): Grundschule -> primary; secondary types -> secondary; types that combine
primary and secondary grades (Grund- und Hauptschule, Oberschule mit Grundschule, Gemeinschaftsschule in BE/SN/TH,
Waldorfschule, Volksschule) -> multiple; Förderschulen and unclear types -> unknown. BW uses INSPIRE service types
(primaryEducation, lowerSecondaryEduction, upperSecondaryEducation, education); SH uses a bit mask
(1 Grundschule, 8 Förderzentrum, 32 Gymnasium, 128 berufsbildende Schule, 256 freie Trägerschaft, 1024
Gemeinschaftsschule, 2048 Gemeinschaftsschule mit Oberstufe; 4096 and 8192 are not school types).

Management. mgmt_type_raw is '<Land>|<value used>' and is translated only through pipeline/crosswalks/de_jedeschule.csv:
  BE, BY, MV: legal_status. NI, NW: legal_status, plus '|kirchlicher Träger' when the status is not public and the
  provider matches CHURCH_RE. ST: provider (its legal_status holds school-type text). HB: provider. RP: provider
  (the operator's name). TH: raw Traeger (the operator's name or kind). HH: raw rechtsform. BB: raw
  schultraeger_grp and traeger ('o: Gemeinde', 'p: Erzbistum o.Bistum (kath.)'). SL: raw Trägersch. SH: raw
  main_school_type (256 = freie Trägerschaft). BW: the ministry's Schulfinder status, joined on its site UUID,
  with the ministry's Dienststellenschlüssel convention as a fallback. HE: Rechtsform from the statistical
  office's school directories, joined on Schulnummer. SN: legal_status_key and operator from the official
  Schuldatenbank API, joined on its numeric Einrichtungs-ID.

Coordinates. Points whose latitude and longitude are swapped (the swapped pair falls in Germany) are swapped back and
flagged; other points outside Germany's bounding box are dropped.
"""
from __future__ import annotations

import json
import re
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlencode

import duckdb
from openpyxl import load_workbook

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

SNAPSHOT = "2026-11-28"
CSV = f"jedeschule-data-{SNAPSHOT}.csv"
URL = f"https://jedeschule.codefor.de/csv-data/{CSV}"
BW_DIRECTORY = "https://lobw.kultus-bw.de/didsuche/"
BW_MAP = "https://schulfinder.kultus-bw.de"
BW_DISTRICTS_URL = f"{BW_MAP}/api/admin_units/5?return_ids=true&wildcard=true"
BW_SCHOOLS_URL = f"{BW_MAP}/api/schools"
BW_DISTRICTS_FILE = "bw-schulfinder-districts.json"
BW_SCHOOLS_FILE = "bw-schulfinder-2026-12-04-district-{district}.json"
HE_DIRECTORY = "https://statistik.hessen.de/publikationen/verzeichnisse"
HE_FILES = ("verz-6_26.xlsx", "verz-7_26.xlsx")
HE_DOWNLOAD = "https://statistik.hessen.de/sites/statistik.hessen.de/files/2026-08/"
SN_API_DOCS = "https://schuldatenbank.sachsen.de/docs/api.html"
SN_FIELDS = ("id", "institution_key", "legal_status_key", "owner_name", "owner_type")
SN_QUERY = urlencode([("format", "json"), ("limit", "10000"), ("owner_extended", "yes"), ("building", "no")]
                     + [("fields[]", field) for field in SN_FIELDS])
SN_URL = f"https://schuldatenbank.sachsen.de/api/v1/schools?{SN_QUERY}"
SN_FILE = "sn-management-2026-12-04.json"

META = {
    "source": "de_jedeschule",
    "country_iso3": "DEU",
    "name": f"jedeschule.de combined school registers of the 16 Länder (snapshot {SNAPSHOT})",
    "publisher": "jedeschule.de (Datenschule / Code for Germany), from the school registers of the 16 Länder",
    "url": "https://jedeschule.codefor.de/docs",
    "download_urls": [URL, BW_DISTRICTS_URL, BW_SCHOOLS_URL, *(HE_DOWNLOAD + name for name in HE_FILES), SN_URL],
    "licence": ("Datenlizenz Deutschland and Länder terms, via jedeschule.de (CC BY 3.0). "
                "Hessen Statistik permits copying and redistribution with attribution (workbook Impressum). "
                "BW Schulfinder and Sachsen Schuldatenbank API: Not stated for the data"),
    "licence_url": "https://www.govdata.de/dl-de/by-2-0",
    "reference_year": int(SNAPSHOT[:4]),
    "notes": ("General and vocational schools of the 16 Länder registers as scraped weekly by jedeschule.de; "
              "Hochschulen, Fachschulen, typed health-profession schools and administrative bodies removed, and the "
              "Bavarian geodata layer that repeats the KM register dropped. Health schools and Schulkindergärten "
              "filed under general vocational types remain. Records are sites in some Länder (BW, HH, SH branches) "
              f"and schools in others. BW: Kultusministerium / IBBW Schulfinder, with school-number rules from "
              f"{BW_DIRECTORY}. Undocumented endpoint: {BW_DISTRICTS_URL} lists districts, and "
              f"{BW_SCHOOLS_URL}?district=<id>&owner=1&outposts=1 returns each district's public and private sites. "
              f"HE: Hessisches Statistisches Landesamt, 2026 general and vocational directories ({HE_DIRECTORY}). "
              f"SN: Sächsische Schuldatenbank (Staatsministerium für Kultus), documented at {SN_API_DOCS}."),
}

LAENDER = {"BB", "BE", "BW", "BY", "HB", "HE", "HH", "MV", "NI", "NW", "RP", "SH", "SL", "SN", "ST", "TH"}
BBOX = (5.8, 15.1, 47.2, 55.1)   # Germany (lon_min, lon_max, lat_min, lat_max)
BY_GEO_LAYER = "BY-SCHUL_"
BY_GS_MS = "Grund- u. Mittel-/Hauptschulen"

# Church or religious operator, applied to the provider of non-public NI and NW schools.
CHURCH_RE = re.compile(
    r"\bkirch(e|en|lich|engemeinde|enkreis)?\b|landeskirch|freikirch|kirchlich|bistum|bischof|bischöf|diözes|caritas"
    r"|diakon|evangel|\bev\.|kathol|\bkath\.|christl|ökumen|kongregation|\borden|kloster|abtei|marienschwestern"
    r"|salesian|vinzent|dominikaner|franziskaner|ursulin|jesuit|adventist|jüdisch|islam", re.I)

# Scope: (Land or '*', exact school_type) -> category. Categories are logged as the drop detail.
_HIGHER = "higher education"
_HEALTH = "school of the health professions"
_FACH = "Fachschule/Fachakademie (post-secondary further training)"
_ADMIN = "administrative or teacher-training body"
_OTHER = "not a general or vocational school"
OUT_OF_SCOPE = {
    ("*", "Hochschule"): _HIGHER, ("*", "Fachhochschule"): _HIGHER, ("*", "Universität"): _HIGHER,
    ("*", "Berufsakademie"): _HIGHER, ("BY", "Studienkollegs"): _HIGHER, ("HH", "Studienkolleg"): _HIGHER,
    ("BY", "Berufsfachschulen des Gesundheitswesens"): _HEALTH, ("HB", "Schule des Gesundheitswesens"): _HEALTH,
    ("RP", "BEA"): _HEALTH,
    ("BB", "Fachschule"): _FACH, ("BE", "Fachschule"): _FACH, ("SN", "Fachschule"): _FACH, ("HH", "Fachschule"): _FACH,
    ("BY", "Fachakademien"): _FACH, ("BY", "Fachakademien für Landwirtschaft"): _FACH,
    ("BY", "Gewerbliche Fachschulen"): _FACH, ("BY", "Landwirtschaftliche Fachschulen"): _FACH,
    ("BY", "Hauswirtschaftliche und sozialberufliche Fachschulen"): _FACH, ("BY", "Hauswirtschaftliche Fachschulen"): _FACH,
    ("BY", "Kaufmännische Fachschulen"): _FACH, ("BY", "Sonstige Fachschulen"): _FACH,
    ("BW", "administrationForEducation"): _ADMIN, ("HE", "Staatliches Schulamt"): _ADMIN,
    ("HE", "Studienseminar Grund-, Haupt-, Real- und Sonderschulen"): _ADMIN, ("HE", "Studienseminar Gymnasien"): _ADMIN,
    ("HE", "Studienseminar Berufliche Schulen"): _ADMIN, ("HE", "Hessisches Kultusministerium"): _ADMIN,
    ("HE", "Fiktive Dienststelle"): _ADMIN, ("HE", "Allgemeine Dienststelle"): _ADMIN, ("HE", "Sonstige Dienststelle"): _ADMIN,
    ("NI", "Studienseminar"): _ADMIN, ("RP", "Studienseminar"): _ADMIN, ("SL", "Studienseminare"): _ADMIN,
    ("NW", "Schulaufsicht"): _ADMIN, ("NW", "ZfsL"): _ADMIN, ("NW", "Seminar Gymnasien und Gesamtschulen"): _ADMIN,
    ("NW", "Seminar Grundschule"): _ADMIN, ("NW", "Seminar Haupt-, Real- und Gesamtschulen"): _ADMIN,
    ("NW", "Seminar sonderpädagogische Förderung"): _ADMIN, ("NW", "Seminar Berufskolleg"): _ADMIN,
    ("HB", "ReBUZ"): _ADMIN,
    ("BE", "Volkshochschule"): _OTHER, ("TH", "Volkshochschule"): _OTHER, ("TH", "Musikschule"): _OTHER,
    ("TH", "Schullandheim"): _OTHER, ("TH", "Schülerakademie"): _OTHER,
}

# Level: Land-specific exact types first, then patterns on the type text.
_BW = {"primaryEducation": "primary", "lowerSecondaryEduction": "secondary", "upperSecondaryEducation": "secondary",
       "education": "unknown"}
_GEMS_WITH_PRIMARY = {"BE", "SN", "TH"}   # Gemeinschaftsschule spans primary and secondary grades in these Länder
_LEVEL_EXACT = {
    ("SN", "Oberschule+"): "multiple",                     # grades 1-10
    ("SN", "Schule nach §63d SächsSchulG"): "unknown",     # Schulversuche, mixed spans
    ("BY", "Schulen besonderer Art"): "secondary",         # Gesamtschulen
    ("TH", "Thüringer Gemeinschaftsschule"): "multiple",
    ("BE", "Volkshochschul-Kolleg"): "secondary",          # second-chance Abitur
}
_SPECIAL = re.compile(r"förderschul|förderzentr|förderschwerp|sonderpäd|sonderschul|klinik|kranke|"
                      r"bildungs- und beratungszentren|sonderberufs", re.I)
_PRIMARY = re.compile(r"grundschul|\bgrund-|\bgrund und\b|primarstufe", re.I)
_SECONDARY = re.compile(r"hauptschul|mittelschul|realschul|gymnas|gesamtschul|gesamt-|oberschul|sekundar|regelschul"
                        r"|regionale schule|stadtteilschul|mittelstufe|förderstufe|orientierungsstufe|beruf|fachobersch"
                        r"|wirtschaftsschul|kolleg|abend|\bosz\b|oberstufe|\bgost\b|\bzbw\b|zweiten bildungsweg"
                        r"|erwachsenenschul|sportschul|lyzeum|werkreal|bildungsgang", re.I)
_MULTI_TYPES = re.compile(r"waldorf|volksschul|hiberniaschul|primus", re.I)


def _clean(s: str | None) -> str | None:
    if s is None:
        return None
    s = re.sub(r"\s+", " ", s.replace("\xa0", " ")).strip()
    return s or None


def _sh_bits(st: str | None) -> int | None:
    try:
        return int(st) if st not in (None, "") else None
    except ValueError:
        return None


def _level(land: str, st: str | None, r: dict) -> str:
    if land == "BW":
        return _BW.get(st or "", "unknown")
    if land == "SH":
        bits = (_sh_bits(r["sh_type"]) or 0) | (_sh_bits(r["sh_main"]) or 0)
        if not bits:
            return "unknown"
        p, s = bool(bits & 1), bool(bits & (32 | 128 | 1024 | 2048))
        if bits & 8 and not (p or s):
            return "unknown"
        return "multiple" if p and s else "primary" if p else "secondary" if s else "unknown"
    if st is None:
        return "unknown"
    if (land, st) in _LEVEL_EXACT:
        return _LEVEL_EXACT[(land, st)]
    if land == "BY" and st == BY_GS_MS:
        # The KM register files every Grund- and Mittelschule under one type; the branches show which it is.
        ausb = r["by_ausb"] or ""
        p, s = "Grundschule" in ausb, bool(re.search(r"Mittelschule|Mittlerer-Reife", ausb))
        return "multiple" if p and s else "primary" if p else "secondary" if s else "unknown"
    if _SPECIAL.search(st) and "förderstufe" not in st.lower():
        return "unknown"
    if _MULTI_TYPES.search(st):
        return "multiple"
    if re.search(r"gemeinschaftsschul", st, re.I):
        return "multiple" if land in _GEMS_WITH_PRIMARY or _PRIMARY.search(st) else "secondary"
    parts = st.split("|") if land == "HH" else [st]
    p = any(_PRIMARY.search(x) for x in parts)
    s = any(_SECONDARY.search(x) for x in parts)
    return "multiple" if p and s else "primary" if p else "secondary" if s else "unknown"


def _mgmt_raw(land: str, r: dict) -> str:
    def v(x):
        return _clean(x) or "(missing)"
    if land in ("BE", "BY", "MV"):
        return f"{land}|{v(r['legal_status'])}"
    if land in ("NI", "NW"):
        status = v(r["legal_status"])
        church = status not in ("Öffentlich", "in öffentlicher Trägerschaft") and r["provider"] \
            and CHURCH_RE.search(r["provider"])
        return f"{land}|{status}" + ("|kirchlicher Träger" if church else "")
    if land in ("ST", "HB", "RP"):
        return f"{land}|{v(r['provider'])}"
    if land == "TH":
        return f"TH|{v(r['th_traeger'])}"
    if land == "HH":
        return f"HH|{v(r['hh_rechtsform'])}"
    if land == "BB":
        return f"BB|{v(r['bb_grp'])}: {v(r['bb_traeger'])}" if r["bb_grp"] else "BB|(missing)"
    if land == "SL":
        return f"SL|{v(r['sl_traeger'])}"
    if land == "SH":
        return f"SH|main_school_type={v(r['sh_main'])}"
    return f"{land}|(no ownership field)"


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    common.fetch(URL, directory / CSV, refresh=refresh,
                 note=f"jedeschule.de weekly CSV dump of all Länder school registers, snapshot {SNAPSHOT}")
    for name in HE_FILES:
        common.fetch(HE_DOWNLOAD + name, directory / name, refresh=refresh,
                     note="Hessisches Statistisches Landesamt, 2026 school directory (reuse with attribution)")
    common.fetch(SN_URL, directory / SN_FILE, refresh=refresh, tries=1, timeout=60,
                 note="Sächsische Schuldatenbank public schools API ownership fields (licence not stated)")
    common.fetch(BW_DISTRICTS_URL, directory / BW_DISTRICTS_FILE, refresh=refresh, tries=1, timeout=60,
                 note="Kultusministerium / IBBW Schulfinder district IDs (data licence not stated)")
    for district in _bw_districts(directory):
        path = directory / BW_SCHOOLS_FILE.format(district=district)
        if refresh or not path.exists():
            time.sleep(2)
        url = f"{BW_SCHOOLS_URL}?{urlencode({'district': district, 'owner': 1, 'outposts': 1})}"
        common.fetch(url, path, refresh=refresh, tries=1, timeout=60,
                     note=f"Kultusministerium / IBBW Schulfinder for district {district} (data licence not stated)")


def _bw_districts(directory: Path) -> list[str]:
    data = json.loads((directory / BW_DISTRICTS_FILE).read_bytes())
    districts = sorted({row["value"] for row in data["results"]}, key=int)
    if not data["success"] or len(districts) != 44:
        raise ValueError("BW Schulfinder: expected all 44 districts")
    return districts


def _land_management(log: DropLog) -> dict[str, dict[str, str]]:
    """Status by official site or school ID. Conflicting evidence leaves the point untyped."""
    directory = raw_dir(META)
    evidence = {land: defaultdict(set) for land in ("BW", "HE", "SN")}

    for district in _bw_districts(directory):
        path = directory / BW_SCHOOLS_FILE.format(district=district)
        data = json.loads(path.read_bytes())
        if data["hits"] != len(data["schools"]) or not 0 < data["hits"] < 500:
            raise ValueError(f"BW Schulfinder: incomplete school list for district {district}")
        for index, row in enumerate(data["schools"], 1):
            if row["uuid"]:
                evidence["BW"][row["uuid"]].add(f"BW|Schulfinder official={row['official']}")
            else:
                log.add(META["source"], f"{path.name}:{index}", "register_management_missing_join_key",
                        "BW Schulfinder site UUID is missing")

    for name in HE_FILES:
        workbook = load_workbook(directory / name, read_only=True, data_only=True)
        try:
            rows = workbook["Schulverzeichnis"].values
            header = next(rows)
            id_col = header.index("Schul-nummer")
            status_col = header.index("Rechtsform\n1 = öffentlich\n2 = privat")
            next(rows)  # second header row for the enrolment columns
            for index, row in enumerate(rows, 3):
                school_id, status = row[id_col], row[status_col]
                if school_id is None and status is None:
                    continue  # blank layout rows below the directory
                if school_id is None:
                    log.add(META["source"], f"{name}:{index}", "register_management_missing_join_key",
                            "HE directory school number is missing")
                    continue
                evidence["HE"][str(school_id)].add(f"HE|Rechtsform={status}")
        finally:
            workbook.close()

    schools = json.loads((directory / SN_FILE).read_bytes())
    if not 0 < len(schools) < 10_000:
        raise ValueError("SN Schuldatenbank: incomplete schools API result")
    for index, row in enumerate(schools, 1):
        if row["id"] is None:
            log.add(META["source"], f"{SN_FILE}:{index}", "register_management_missing_join_key",
                    "SN Schuldatenbank institution ID is missing")
            continue
        status = row["legal_status_key"]
        church = status == "02" and (row["owner_type"] == "21" or CHURCH_RE.search(row["owner_name"] or ""))
        value = f"SN|Rechtsform={status}" + ("|kirchlicher Träger" if church else "")
        evidence["SN"][str(row["id"])].add(value)

    management = {}
    for land, schools in evidence.items():
        management[land] = {}
        for key, values in sorted(schools.items()):
            if len(values) == 1:
                management[land][key] = next(iter(values))
            else:
                log.add(META["source"], f"{land}-{key}", "register_management_conflict_flag",
                        ", ".join(sorted(values)))
                management[land][key] = f"{land}|(conflicting ownership)"
    return management


def _supplemented_management(land: str, row: dict, management: dict[str, str]) -> str | None:
    if land != "BW":
        return management.get(row["id"].split("-", 1)[1])

    value = management.get(row["bw_uuid"])
    school_id = row["id"].split("-", 1)[1]
    # The ministry directory explicitly labels 041… as public and 043… as private.
    if re.fullmatch(r"04[13][0-9]{5}", school_id):
        prefix = school_id[:3]
        if value is None:
            return f"BW|Dienststellenschlüssel={prefix}"
        official = "0" if prefix == "041" else "1"
        if value != f"BW|Schulfinder official={official}":
            return "BW|(conflicting ownership)"
    return value


def _load(con: duckdb.DuckDBPyConnection) -> list[dict]:
    path = raw_dir(META) / CSV
    con.execute(f"""CREATE OR REPLACE TABLE raw AS SELECT * FROM read_csv('{path}', header=true, all_varchar=true,
        quote='"', escape='"', encoding='utf-8', strict_mode=true)""")
    cols = [r[0] for r in con.execute("DESCRIBE raw").fetchall()]
    need = ["id", "name", "school_type", "legal_status", "provider", "raw", "latitude", "longitude", "state"]
    missing = [c for c in need if c not in cols]
    assert not missing, f"de_jedeschule: missing columns {missing}"
    n, n_ids = con.execute("SELECT count(*), count(DISTINCT id) FROM raw").fetchone()
    assert n == n_ids, "de_jedeschule: repeated ids in the dump"
    states = {s for (s,) in con.execute("SELECT DISTINCT state FROM raw").fetchall()}
    assert states <= LAENDER, f"de_jedeschule: unexpected state codes {states - LAENDER}"
    q = """SELECT id, state, name, school_type, legal_status, provider,
            try_cast(latitude AS DOUBLE) AS lat, try_cast(longitude AS DOUBLE) AS lon,
            json_extract_string(raw, '$.schultraeger_grp') AS bb_grp, json_extract_string(raw, '$.traeger') AS bb_traeger,
            json_extract_string(raw, '$.rechtsform') AS hh_rechtsform,
            json_extract_string(raw, '$."Trägersch"') AS sl_traeger, json_extract_string(raw, '$.Traeger') AS th_traeger,
            json_extract_string(raw, '$.main_school_type') AS sh_main, json_extract_string(raw, '$.school_type') AS sh_type,
            json_extract(raw, '$.ausbildungsrichtungen')::VARCHAR AS by_ausb,
            json_extract_string(raw, '$.uuid') AS bw_uuid
        FROM raw ORDER BY id"""
    cur = con.execute(q)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def build(log: DropLog) -> dict:
    src = META["source"]
    con = duckdb.connect()
    rows = _load(con)
    management = _land_management(log)
    lon0, lon1, lat0, lat1 = BBOX
    inside = lambda la, lo: la is not None and lo is not None and lat0 <= la <= lat1 and lon0 <= lo <= lon1  # noqa: E731
    out = []
    for r in rows:
        sid, land, st = r["id"], r["state"], _clean(r["school_type"])
        if sid.startswith(BY_GEO_LAYER):
            log.add(src, sid, "register_duplicate_layer", "BY Schulstandorte geodata layer repeats the KM register "
                                                          "without legal status")
            continue
        cat = OUT_OF_SCOPE.get((land, st)) or OUT_OF_SCOPE.get(("*", st))
        if cat:
            log.add(src, sid, "register_out_of_scope", f"{land} {st}: {cat}")
            continue
        lat, lon = r["lat"], r["lon"]
        if lat is not None and lon is not None and not (abs(lat) < 1e-6 and abs(lon) < 1e-6) and not inside(lat, lon):
            if inside(lon, lat):
                log.add(src, sid, "register_swapped_coordinates_flag", f"{lat},{lon} read as {lon},{lat}")
                lat, lon = lon, lat
            else:
                log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
        raw_type = _mgmt_raw(land, r)
        if land in management:
            raw_type = _supplemented_management(land, r, management[land]) or raw_type
            if raw_type == "BW|(conflicting ownership)":
                log.add(src, sid, "register_management_conflict_flag",
                        "BW Schulfinder status and ministry school-number convention disagree or UUID is ambiguous")
        out.append((sid, lat, lon, _level(land, st, r), raw_type, _clean(r["name"])))

    xw = load_crosswalk(src)
    con.execute("CREATE OR REPLACE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    con.execute("CREATE OR REPLACE TABLE s (sid VARCHAR, lat DOUBLE, lon DOUBLE, level VARCHAR, raw VARCHAR, name VARCHAR)")
    con.executemany("INSERT INTO s VALUES (?, ?, ?, ?, ?, ?)", out)
    for value, n in con.execute("""SELECT raw, count(*) FROM s WHERE raw NOT IN (SELECT value FROM xw)
            GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, value, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")
    con.execute(f"""CREATE OR REPLACE TABLE reg AS
        SELECT '{src}' AS source, s.sid AS source_id, '{META['country_iso3']}' AS country_iso3, s.lat, s.lon, s.level,
               s.raw AS mgmt_type_raw, coalesce(xw.mgmt_type, 'unknown') AS mgmt_type,
               {META['reference_year']}::INTEGER AS year, s.name, coalesce(xw.grp, 'unknown') AS "group"
        FROM s LEFT JOIN xw ON s.raw = xw.value
        ORDER BY source_id""")
    stats = write_points(con, "reg", META, log)
    stats["by_land"] = dict(con.execute("SELECT split_part(source_id, '-', 1), count(*) FROM _ok GROUP BY 1 "
                                        "ORDER BY 1").fetchall())
    stats["management_by_land"] = {
        land: dict(zip(("matched", "school_number_only", "public", "private", "religious", "unmatched", "unknown"),
                       counts))
        for land, *counts in con.execute("""SELECT split_part(source_id, '-', 1) AS land,
            count(*) FILTER (WHERE mgmt_type_raw NOT LIKE '%|(no ownership field)'
                               AND mgmt_type_raw NOT LIKE 'BW|Dienststellenschlüssel=%'),
            count(*) FILTER (WHERE mgmt_type_raw LIKE 'BW|Dienststellenschlüssel=%'),
            count(*) FILTER (WHERE "group" = 'public'),
            count(*) FILTER (WHERE "group" = 'private'),
            count(*) FILTER (WHERE "group" = 'religious'),
            count(*) FILTER (WHERE mgmt_type_raw LIKE '%|(no ownership field)'
                               OR mgmt_type_raw LIKE 'BW|Dienststellenschlüssel=%'),
            count(*) FILTER (WHERE "group" = 'unknown')
        FROM _ok WHERE land IN ('BW', 'HE', 'SN') GROUP BY 1 ORDER BY 1""").fetchall()
    }
    con.close()
    return stats
