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
  main_school_type (256 = freie Trägerschaft). BW, HE, SN: no public/private field, so '(no ownership field)'.

Coordinates. Points whose latitude and longitude are swapped (the swapped pair falls in Germany) are swapped back and
flagged; other points outside Germany's bounding box are dropped.
"""
from __future__ import annotations

import re

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

SNAPSHOT = "2026-11-28"
CSV = f"jedeschule-data-{SNAPSHOT}.csv"
URL = f"https://jedeschule.codefor.de/csv-data/{CSV}"

META = {
    "source": "de_jedeschule",
    "country_iso3": "DEU",
    "name": f"jedeschule.de combined school registers of the 16 Länder (snapshot {SNAPSHOT})",
    "publisher": "jedeschule.de (Datenschule / Code for Germany), from the school registers of the 16 Länder",
    "url": "https://jedeschule.codefor.de/docs",
    "download_urls": [URL],
    "licence": "Datenlizenz Deutschland and Länder terms, via jedeschule.de (CC BY 3.0)",
    "licence_url": "https://www.govdata.de/dl-de/by-2-0",
    "reference_year": int(SNAPSHOT[:4]),
    "notes": ("General and vocational schools of the 16 Länder registers as scraped weekly by jedeschule.de; "
              "Hochschulen, Fachschulen, typed health-profession schools and administrative bodies removed, and the "
              "Bavarian geodata layer that repeats the KM register dropped. BW, HE and SN publish no public/private "
              "field (management unknown); health schools and Schulkindergärten filed under general vocational "
              "types remain. Records are sites in some Länder (BW, HH, SH branches) and schools in others."),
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
    common.fetch(URL, raw_dir(META) / CSV, refresh=refresh,
                 note=f"jedeschule.de weekly CSV dump of all Länder school registers, snapshot {SNAPSHOT}")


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
            json_extract(raw, '$.ausbildungsrichtungen')::VARCHAR AS by_ausb
        FROM raw ORDER BY id"""
    cur = con.execute(q)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def build(log: DropLog) -> dict:
    src = META["source"]
    con = duckdb.connect()
    rows = _load(con)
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
        out.append((sid, lat, lon, _level(land, st, r), _mgmt_raw(land, r), _clean(r["name"])))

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
    con.close()
    return stats
