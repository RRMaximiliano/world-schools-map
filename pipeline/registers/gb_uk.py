"""United Kingdom: combined official school registers of England, Scotland, Wales and Northern Ireland.

Sources combined (all Open Government Licence v3.0):
  ENG  Department for Education Get Information About Schools (GIAS) daily CSV (2026-12-03). British National Grid
       (OSGB36 EPSG:27700) easting/northing converted to WGS84 via Airy 1830 Transverse Mercator inverse + 7-parameter
       Helmert datum shift (~3 m accuracy).
  SCT  Scottish Government 'Scottish School Roll and Locations' ArcGIS MapServer (publicly funded Local Authority and
       Grant Aided schools, with WGS84 coordinates). Independent schools (~90) are not included because the separate
       gov.scot register sits behind a bot challenge and has no coordinates.
  WLS  Welsh Government 'Address list of schools' ODS (Oct 2026: Maintained, Independent and PRU sheets) joined to
       DataMapWales WFS 'geonode:maintained_schools_wg' (WGS84) for maintained schools, falling back to GIAS Welsh
       establishment BNG coordinates (which also geolocate 45 of 79 independent schools and 17 of 25 PRUs).
  NIR  Department of Education NI 'School Locations' CSV (Open Data NI, Feb 2016) with WGS84 coordinates.

Scope. Primary, secondary, all-through/middle, special schools and PRUs are kept. Closed/proposed establishments,
nursery/pre-primary-only schools, universities, FE colleges, sixth-form consortia, overseas/offshore schools, online
providers, secure units and peripatetic services are dropped.
"""
from __future__ import annotations

import csv
import json
import math
import xml.etree.ElementTree as ET
import zipfile

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

# England's GIAS extract and the Welsh address list are republished under new dated addresses. A normal run uses the
# cached copies (eng_gias.csv, wls_address_list.ods); a refresh finds the current addresses first.
GIAS_DATE = "20261203"   # the extract used by the cached copy; a refresh takes the newest one
URL_ENG = f"https://ea-edubase-api-prod.azurewebsites.net/edubase/downloads/public/edubasealldata{GIAS_DATE}.csv"
URL_ENG_DAILY = "https://ea-edubase-api-prod.azurewebsites.net/edubase/downloads/public/edubasealldata{}.csv"
URL_WLS_PAGE = "https://www.gov.wales/address-list-schools"
URL_WLS_ODS = "https://www.gov.wales/sites/default/files/publications/2026-10/address-list-schools-values.ods"
URL_WLS_WFS = ("https://datamap.gov.wales/geoserver/ows?service=WFS&version=2.0.0&request=GetFeature"
               "&typeNames=geonode:maintained_schools_wg&outputFormat=application/json&srsName=EPSG:4326")
URL_SCT_BASE = ("https://maps.gov.scot/server/rest/services/ScotGov/UtilityGovernmental/MapServer/0/query"
                "?where=1%3D1&outFields=seedcode,schooltype,centretype,schoolname,denomination,latitude,longitude"
                "&returnGeometry=false&orderByFields=seedcode&resultRecordCount=1000&f=json&resultOffset=")
URL_NIR = ("https://admin.opendatani.gov.uk/dataset/39cd6af4-8fed-4ac9-9620-577a2190bb34/resource/"
           "d0947faf-5d84-4ce4-80dd-ce4fa0e1c0d5/download/locate-a-school-open-data-feb-2016.csv")

SCT_OFFSETS = (0, 1000, 2000)

META = {
    "source": "gb_uk",
    "country_iso3": "GBR",
    "name": "UK school registers: England GIAS, Scotland School Roll, Wales Address List/DataMapWales, NI School Locations",
    "publisher": ("Department for Education (England); Scottish Government; Welsh Government; "
                  "Department of Education (Northern Ireland)"),
    "url": "https://get-information-schools.service.gov.uk/",
    "download_urls": [URL_ENG, URL_WLS_ODS, URL_WLS_WFS, *(f"{URL_SCT_BASE}{o}" for o in SCT_OFFSETS), URL_NIR],
    "licence": "Open Government Licence v3.0 (OGL v3.0)",
    "licence_url": "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/",
    "reference_year": 2026,
    "notes": ("Combines all four UK nations. England GIAS (2026-12-03, BNG EPSG:27700 converted to WGS84): academies, "
              "free schools, CTCs and non-maintained special schools are private_government_dependent (group religious "
              "when religious character or diocese is recorded); maintained schools are public (voluntary aided get "
              "group religious when religious character/diocese is recorded); independent schools are "
              "private_independent. Scotland (2,483 publicly funded schools from SpatialData.gov.scot; ~90 independent "
              "schools omitted as the gov.scot list is behind a WAF and has no coordinates). Wales (Oct 2026 ODS + "
              "DataMapWales WFS + GIAS fallback; 34 independent schools and 8 PRUs lack coordinates). Northern Ireland "
              "(Open Data NI Feb 2016 snapshot, year=2016)."),
}

BBOX = (-8.7, 2.0, 49.8, 61.0)   # UK (lon_min, lon_max, lat_min, lat_max)

ENG_KEEP_TYPES = {
    "Community school", "Community special school", "Foundation school", "Foundation special school",
    "Voluntary controlled school", "Voluntary aided school", "Pupil referral unit",
    "Academy converter", "Academy sponsor led", "Academy special converter", "Academy special sponsor led",
    "Academy alternative provision converter", "Academy alternative provision sponsor led",
    "Academy 16-19 converter", "Academy 16 to 19 sponsor led", "Academy secure 16 to 19",
    "Free schools", "Free schools special", "Free schools alternative provision", "Free schools 16 to 19",
    "University technical college", "Studio schools", "City technology college", "Non-maintained special school",
    "Other independent school", "Other independent special school",
}
ENG_RELIG_TYPES = ENG_KEEP_TYPES - {
    "Community school", "Community special school", "Foundation school", "Foundation special school",
    "Voluntary controlled school", "Pupil referral unit",
}
NO_RELIG = {"", "Does not apply", "None", "Not applicable"}


def bng_to_wgs84(e: float, n: float) -> tuple[float, float]:
    """OSGB36 British National Grid (EPSG:27700) easting, northing -> WGS84 (lat, lon) in degrees.

    Uses the Ordnance Survey Transverse Mercator inverse on Airy 1830 followed by the standard 7-parameter Helmert
    transformation from OSGB36 to WGS84 (~3 m accuracy across Great Britain).
    """
    a, b, f0 = 6377563.396, 6356256.909, 0.9996012717
    lat0, lon0 = math.radians(49.0), math.radians(-2.0)
    n0, e0 = -100000.0, 400000.0
    e2 = 1.0 - (b * b) / (a * a)
    nn = (a - b) / (a + b)
    n2, n3 = nn * nn, nn * nn * nn

    lat, m_val = lat0, 0.0
    for _ in range(10):
        lat = (n - n0 - m_val) / (a * f0) + lat
        ma = (1 + nn + 1.25 * n2 + 1.25 * n3) * (lat - lat0)
        mb = (3 * nn + 3 * n2 + 2.625 * n3) * math.sin(lat - lat0) * math.cos(lat + lat0)
        mc = (1.875 * n2 + 1.875 * n3) * math.sin(2 * (lat - lat0)) * math.cos(2 * (lat + lat0))
        md = (35.0 / 24.0 * n3) * math.sin(3 * (lat - lat0)) * math.cos(3 * (lat + lat0))
        m_val = b * f0 * (ma - mb + mc - md)
        if abs(n - n0 - m_val) < 1e-5:
            break

    sin_l, cos_l, tan_l = math.sin(lat), math.cos(lat), math.tan(lat)
    nu = a * f0 / math.sqrt(1 - e2 * sin_l * sin_l)
    rho = a * f0 * (1 - e2) / ((1 - e2 * sin_l * sin_l) ** 1.5)
    eta2 = nu / rho - 1.0
    t2, t4, t6 = tan_l ** 2, tan_l ** 4, tan_l ** 6
    sec_l = 1.0 / cos_l
    nu3, nu5, nu7 = nu ** 3, nu ** 5, nu ** 7

    vii = tan_l / (2 * rho * nu)
    viii = tan_l / (24 * rho * nu3) * (5 + 3 * t2 + eta2 - 9 * t2 * eta2)
    ix = tan_l / (720 * rho * nu5) * (61 + 90 * t2 + 45 * t4)
    x = sec_l / nu
    xi = sec_l / (6 * nu3) * (nu / rho + 2 * t2)
    xii = sec_l / (120 * nu5) * (5 + 28 * t2 + 24 * t4)
    xiia = sec_l / (5040 * nu7) * (61 + 662 * t2 + 1320 * t4 + 720 * t6)

    de = e - e0
    lat_os = lat - vii * de ** 2 + viii * de ** 4 - ix * de ** 6
    lon_os = lon0 + x * de - xi * de ** 3 + xii * de ** 5 - xiia * de ** 7

    sp, cp = math.sin(lat_os), math.cos(lat_os)
    nu1 = a / math.sqrt(1 - e2 * sp * sp)
    x1, y1, z1 = nu1 * cp * math.cos(lon_os), nu1 * cp * math.sin(lon_os), nu1 * (1 - e2) * sp

    tx, ty, tz, s = 446.448, -125.157, 542.060, -20.4894e-6
    rx, ry, rz = math.radians(0.1502 / 3600), math.radians(0.2470 / 3600), math.radians(0.8421 / 3600)
    x2 = tx + (1 + s) * x1 - rz * y1 + ry * z1
    y2 = ty + rz * x1 + (1 + s) * y1 - rx * z1
    z2 = tz - ry * x1 + rx * y1 + (1 + s) * z1

    a2, b2 = 6378137.0, 6356752.3141
    e2_2 = 1.0 - (b2 * b2) / (a2 * a2)
    p = math.hypot(x2, y2)
    lat2 = math.atan2(z2, p * (1 - e2_2))
    for _ in range(6):
        nu2 = a2 / math.sqrt(1 - e2_2 * math.sin(lat2) ** 2)
        lat2 = math.atan2(z2 + e2_2 * nu2 * math.sin(lat2), p)
    return math.degrees(lat2), math.degrees(math.atan2(y2, x2))


def _current_eng() -> str:
    """The newest GIAS daily extract, today or up to a week back."""
    import datetime

    import requests
    for k in range(8):
        day = (datetime.date.today() - datetime.timedelta(days=k)).strftime("%Y%m%d")
        r = requests.head(URL_ENG_DAILY.format(day), headers={"User-Agent": common.USER_AGENT}, timeout=(30, 60),
                          allow_redirects=True)
        if r.status_code == 200:
            return URL_ENG_DAILY.format(day)
    raise RuntimeError("no GIAS extract in the last eight days")


def _current_wls() -> str:
    """The ODS linked from the Welsh Government's landing page."""
    import re

    import requests
    r = requests.get(URL_WLS_PAGE, headers={"User-Agent": common.USER_AGENT}, timeout=(30, 60))
    r.raise_for_status()
    m = re.search(r'href="(https://www\.gov\.wales/sites/default/files/publications/[^"]*address-list-schools[^"]*\.ods)"', r.text)
    if not m:
        raise RuntimeError("no address-list ODS link on the Welsh landing page")
    return m.group(1)


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    # Look up the current address on a refresh, or when there is no cached copy (a fresh checkout). Each lookup
    # falls back to the address known at the last build on its own, so one site's failure does not affect the other.
    files = [("eng_gias.csv", _current_eng, URL_ENG, "DfE England GIAS daily extract"),
             ("wls_address_list.ods", _current_wls, URL_WLS_ODS, "Welsh Government address list of schools")]
    for name, lookup, known, note in files:
        url = known
        if refresh or not (d / name).exists():
            try:
                url = lookup()
            except Exception as e:  # noqa: BLE001
                print(f"  could not look up the current address for {name}: {e}")
        common.fetch(url, d / name, refresh=refresh, note=f"{note} ({url.rsplit('/', 1)[-1]})")
    common.fetch(URL_WLS_WFS, d / "wls_maintained_wfs.geojson", refresh=refresh,
                 note="DataMapWales WFS maintained_schools_wg (EPSG:4326)")
    for off in SCT_OFFSETS:
        common.fetch(f"{URL_SCT_BASE}{off}", d / f"sct_roll_offset_{off}.json", refresh=refresh,
                     note=f"Scottish Government ScottishSchoolRoll MapServer offset {off}")
    common.fetch(URL_NIR, d / "nir_locations_2016-02.csv", refresh=refresh,
                 note="Department of Education NI School Locations (Open Data NI, Feb 2016)")


def _eng_level(phase: str, low_s: str, high_s: str) -> str:
    if phase in ("Primary", "Middle deemed primary"):
        return "primary"
    if phase in ("Secondary", "Middle deemed secondary", "16 plus"):
        return "secondary"
    if phase == "All-through":
        return "multiple"
    try:
        low, high = int(low_s), int(high_s)
    except (ValueError, TypeError):
        return "unknown"
    if high <= 11:
        return "primary"
    if low >= 11:
        return "secondary"
    return "multiple"


def _read_ods_sheets(path) -> dict[str, list[list[str]]]:
    ns = {"table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
          "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0"}
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("content.xml"))
    out = {}
    for tbl in root.findall(".//table:table", ns):
        name = tbl.attrib.get("{urn:oasis:names:tc:opendocument:xmlns:table:1.0}name", "")
        if name not in ("Maintained", "Independent", "PRU"):
            continue
        rows = []
        for r_el in tbl.findall("table:table-row", ns):
            vals = []
            for c in r_el.findall("table:table-cell", ns):
                rep = int(c.attrib.get("{urn:oasis:names:tc:opendocument:xmlns:table:1.0}number-columns-repeated", "1"))
                t = " ".join(p.text or "" for p in c.findall(".//text:p", ns)).strip()
                if rep < 30:
                    vals.extend([t] * rep)
            if any(vals):
                rows.append(vals)
        out[name] = rows
    return out


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    out = []   # (source_id, lat, lon, level, mgmt_raw, year, name)

    # 1. England (GIAS) — also collect BNG coordinates for Welsh establishments as fallback.
    gias_wales_xy: dict[str, tuple[float, float]] = {}
    with open(d / "eng_gias.csv", encoding="cp1252", newline="") as f:
        for r in csv.DictReader(f):
            urn = r["URN"].strip()
            grp = r["EstablishmentTypeGroup (name)"].strip()
            typ = r["TypeOfEstablishment (name)"].strip()
            status = r["EstablishmentStatus (name)"].strip()
            e_s, n_s = r["Easting"].strip(), r["Northing"].strip()
            if grp == "Welsh schools":
                wcode = r["LA (code)"].strip() + r["EstablishmentNumber"].strip()
                if wcode and e_s and n_s:
                    try:
                        gias_wales_xy[wcode] = bng_to_wgs84(float(e_s), float(n_s))
                    except ValueError:
                        pass
                if status in ("Open", "Open, but proposed to close"):
                    log.add(src, f"ENG:{urn}", "register_out_of_scope", "Welsh establishment (covered by WLS register)")
                continue
            if status not in ("Open", "Open, but proposed to close"):
                log.add(src, f"ENG:{urn}", "register_inactive", f"status={status}")
                continue
            if typ not in ENG_KEEP_TYPES:
                log.add(src, f"ENG:{urn}", "register_out_of_scope", f"{grp}: {typ}")
                continue
            phase = r["PhaseOfEducation (name)"].strip()
            high_age = r["StatutoryHighAge"].strip()
            if phase == "Nursery" or (high_age.isdigit() and int(high_age) <= 5):
                log.add(src, f"ENG:{urn}", "register_out_of_scope", f"pre-primary only (phase={phase}, high_age={high_age})")
                continue
            lat = lon = None
            if e_s and n_s:
                try:
                    lat, lon = bng_to_wgs84(float(e_s), float(n_s))
                except ValueError:
                    pass
            rel = r["ReligiousCharacter (name)"].strip()
            dio = r["Diocese (name)"].strip()
            is_rel = typ in ENG_RELIG_TYPES and (rel not in NO_RELIG or dio not in NO_RELIG)
            mgmt_raw = f"ENG|{typ}" + ("|religious" if is_rel else "")
            level = _eng_level(phase, r["StatutoryLowAge"].strip(), high_age)
            out.append((f"ENG:{urn}", lat, lon, level, mgmt_raw, 2026, r["EstablishmentName"].strip() or None))

    # 2. Scotland (SpatialData.gov.scot ScottishSchoolRoll MapServer).
    sct_seen = set()
    sct_lvl = {"Primary": "primary", "Secondary": "secondary", "Special": "unknown"}
    for off in SCT_OFFSETS:
        feats = json.loads((d / f"sct_roll_offset_{off}.json").read_text(encoding="utf-8")).get("features", [])
        for feat in feats:
            a = feat["attributes"]
            seed = str(a["seedcode"]).strip()
            if seed in sct_seen:
                continue
            sct_seen.add(seed)
            lat = float(a["latitude"]) if a["latitude"] is not None else None
            lon = float(a["longitude"]) if a["longitude"] is not None else None
            out.append((f"SCT:{seed}", lat, lon, sct_lvl.get(a["schooltype"], "unknown"),
                        f"SCT|{a['centretype'].strip()}", 2026, (a["schoolname"] or "").strip() or None))

    # 3. Wales (Oct 2026 ODS + DataMapWales WFS WGS84 + GIAS fallback).
    wls_wfs = {}
    for feat in json.loads((d / "wls_maintained_wfs.geojson").read_text(encoding="utf-8")).get("features", []):
        p = feat.get("properties") or {}
        g = feat.get("geometry") or {}
        coords = g.get("coordinates")
        if p.get("school_code") and coords and len(coords) >= 2:
            wls_wfs[str(p["school_code"]).strip()] = (float(coords[1]), float(coords[0]))
    sheets = _read_ods_sheets(d / "wls_address_list.ods")
    wls_lvl = {"Primary": "primary", "Secondary": "secondary", "Middle": "multiple", "Special": "unknown"}
    for row in sheets["Maintained"][1:]:
        if len(row) < 9 or not row[0].isdigit():
            continue
        code, name, sector, gov, rel = row[0], row[1], row[4], row[5], row[8]
        if sector == "Nursery":
            log.add(src, f"WLS:{code}", "register_out_of_scope", "Wales maintained nursery school")
            continue
        lat, lon = wls_wfs.get(code) or gias_wales_xy.get(code) or (None, None)
        is_rel = gov == "Voluntary aided" and rel not in ("", "---", "Not available")
        out.append((f"WLS:{code}", lat, lon, wls_lvl.get(sector, "unknown"),
                    f"WLS|{gov}" + ("|religious" if is_rel else ""), 2026, name or None))
    for row in sheets["Independent"][1:]:
        if len(row) < 2 or not row[0].isdigit():
            continue
        code, name = row[0], row[1]
        lat, lon = gias_wales_xy.get(code) or (None, None)
        out.append((f"WLS:{code}", lat, lon, "unknown", "WLS|Independent", 2026, name or None))
    for row in sheets["PRU"][1:]:
        if len(row) < 2 or not row[0].isdigit():
            continue
        code, name = row[0], row[1]
        lat, lon = gias_wales_xy.get(code) or (None, None)
        out.append((f"WLS:{code}", lat, lon, "unknown", "WLS|PRU", 2026, name or None))

    # 4. Northern Ireland (Open Data NI Feb 2016 CSV).
    nir_lvl = {"Primary school": "primary", "Preparatory Schools": "primary",
               "Secondary (non-grammar) school": "secondary", "Secondary (grammar) school": "secondary",
               "Special school": "unknown"}
    with open(d / "nir_locations_2016-02.csv", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            ref = r["Reference"].strip()
            itype = r["Institution_Type"].strip()
            mtype = r["Management_Type"].strip()
            if itype not in nir_lvl:
                log.add(src, f"NIR:{ref}", "register_out_of_scope", f"NI {itype}")
                continue
            lat = float(r["Latitude"]) if r["Latitude"].strip() else None
            lon = float(r["Longitude"]) if r["Longitude"].strip() else None
            if mtype == "Voluntary":
                raw_m = f"NIR|Voluntary|{'preparatory' if itype == 'Preparatory Schools' else 'grammar'}"
            else:
                raw_m = f"NIR|{mtype}"
            out.append((f"NIR:{ref}", lat, lon, nir_lvl[itype], raw_m, 2016, r["Institution_Name"].strip() or None))

    # Filter bounding box, map crosswalk, write parquet.
    lon0, lon1, lat0, lat1 = BBOX
    kept = []
    for row in sorted(out, key=lambda x: x[0]):
        sid, lat, lon = row[0], row[1], row[2]
        if lat is not None and lon is not None and not (abs(lat) < 1e-6 and abs(lon) < 1e-6):
            if not (lon0 <= lon <= lon1 and lat0 <= lat <= lat1):
                log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
        kept.append(row)

    con = duckdb.connect()
    xw = load_crosswalk(src)
    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    con.execute("CREATE TABLE s (sid VARCHAR, lat DOUBLE, lon DOUBLE, level VARCHAR, raw VARCHAR, year INTEGER, name VARCHAR)")
    con.executemany("INSERT INTO s VALUES (?, ?, ?, ?, ?, ?, ?)", kept)
    for val, n in con.execute("""SELECT raw, count(*) FROM s WHERE raw NOT IN (SELECT value FROM xw)
            GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, val, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")
    con.execute(f"""CREATE TABLE reg AS SELECT
            '{src}' AS source, s.sid AS source_id, '{META['country_iso3']}' AS country_iso3,
            s.lat, s.lon, s.level, s.raw AS mgmt_type_raw, coalesce(xw.mgmt_type, 'unknown') AS mgmt_type,
            s.year, s.name, coalesce(xw.grp, 'unknown') AS "group"
        FROM s LEFT JOIN xw ON s.raw = xw.value
        ORDER BY source_id""")
    stats = write_points(con, "reg", META, log)
    stats["by_nation"] = dict(con.execute("SELECT split_part(source_id, ':', 1), count(*) FROM _ok GROUP BY 1 ORDER BY 1").fetchall())
    con.close()
    return stats
