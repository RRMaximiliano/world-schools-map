"""Belgium (Flemish Community): Onderwijs POI WFS joined to AGODI Discimus enrolment data.

Covers primary, secondary, vocational (DBSO / Leertijd) and special-education school sites of the Flemish Community
in Flanders and Dutch-speaking Brussels. Partial coverage of Belgium (complements be_fwb for the French-speaking
Community; the German-speaking Community has no open geocoded file).

Two official Flemish government sources are joined on `NUMMER_INSTELLING` (the `sn=` parameter in each POI's
`LINK1` URL):
1. Digitaal Vlaanderen POI WFS (`geo.api.vlaanderen.be/POI/wfs`, `THEMA_NAAM='Onderwijs'`, Modellicentie Gratis
   Hergebruik) provides coordinates in Belgian Lambert 72 (EPSG:31370) and education sub-types.
2. AGODI's open Discimus provisional enrolment CSV (`agodi.dataplatform-onderwijs.vlaanderen.be`, updated daily)
   provides `NAAM_NET` (Gemeenschapsonderwijs, Officieel gesubsidieerd onderwijs, Vrij gesubsidieerd onderwijs)
   and `NAAM_KOEPEL` (umbrella federation, distinguishing Catholic/Protestant religious networks from non-confessional
   free subsidised schools).

Coordinate quirk: ~340 POI records in the EPSG:31370 WFS layer actually carry Belgian Lambert 2008 (EPSG:3812)
coordinates (+500 km east and +500 km north of Lambert 72). Fetching in native projected coordinates detects these
by range (`x >= 500000` and `y >= 500000`), reprojects them accurately with the EPSG:3812 inverse, and flags them
(`register_lambert2008_reprojected_flag`). About 25 records with Lambert `(0, 0)` are dropped.

Scope. Kept POI types: GewoonLagerOnderwijs, BuitengewoonLagerOnderwijs (primary); VoltijdsGewoonSecundairOnderwijs,
BuitengewoonSecundairOnderwijs, DeeltijdsBeroepssecundairOnderwijs, Leertijd (secondary). Dropped
(`register_out_of_scope`): pre-primary (GewoonKleuteronderwijs, BuitengewoonKleuteronderwijs), part-time arts
academies (DeeltijdsKunstonderwijs), non-school part-time youth centres (DeeltijdseVorming), adult education
(SecundairVolwassenenonderwijs, Basiseducatie), and higher education (Hogescholen, Universiteiten). Kept POIs whose
`sn` has no in-scope enrolment in AGODI (mainly administrative Scholengemeenschapsinstellingen and hospital schools)
are dropped (`register_no_enrolment_or_admin_unit`). Multiple POIs / cycle-split institution numbers sharing the same
site (~1 m) and management network/umbrella are collapsed to one site (`register_collapsed_to_site`).
"""
from __future__ import annotations

import json
import math
import re

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

SNAPSHOT = "2026-12-03"
AGODI_URL = "https://agodi.dataplatform-onderwijs.vlaanderen.be/leerlingenaantallen_discimus_voorlopig.csv"
AGODI_FILE = f"agodi_leerlingenaantallen_{SNAPSHOT}.csv"
WFS_BASE = ("https://geo.api.vlaanderen.be/POI/wfs?service=WFS&version=2.0.0&request=GetFeature"
            "&typeName=POI:POI&outputFormat=application/json"
            "&CQL_FILTER=THEMA_NAAM%3D%27Onderwijs%27&sortBy=POID&count=5000&startIndex=")
WFS_OFFSETS = (0, 5000, 10000)

META = {
    "source": "be_vlaanderen",
    "country_iso3": "BEL",
    "name": "Onderwijsaanbod Vlaanderen en Brussel (POI WFS) + AGODI Discimus school network",
    "publisher": "Departement Onderwijs en Vorming / AGODI & Digitaal Vlaanderen",
    "url": "https://www.vlaanderen.be/onderwijsprofessionals/regelgeving-data-en-onderzoek/data-en-onderzoek/kennisplatform-onderwijs/dataset-voorlopige-leerlingenaantallen-basis-en-secundair-onderwijs",
    "download_urls": [AGODI_URL, *(f"{WFS_BASE}{o}" for o in WFS_OFFSETS)],
    "licence": "Modellicentie voor gratis hergebruik v1.0 (Flemish Open Data)",
    "licence_url": "https://www.vlaanderen.be/digitaal-vlaanderen/onze-oplossingen/open-data/voorwaarden-voor-het-hergebruik-van-overheidsinformatie/modellicentie-gratis-hergebruik",
    "reference_year": 2026,
    "coverage": "the Flemish Community (Flanders and Dutch-speaking schools in Brussels)",
    "notes": ("Partial coverage of Belgium: covers active primary, secondary, vocational and special-education school "
              "sites of the Flemish Community (complements be_fwb). Coordinates from Digitaal Vlaanderen's POI WFS "
              "(projected EPSG:31370; ~340 rows stored in EPSG:3812 detected by range and reprojected with EPSG:3812) "
              "joined on institution number (sn) to AGODI's Discimus enrolment CSV for onderwijsnet and koepel. "
              "Free subsidised schools (Vrij gesubsidieerd onderwijs) are mapped to private_government_dependent "
              "(religious for Kat.Ond.Vla. and IPCO)."),
}

BBOX = (2.5, 6.5, 49.4, 51.6)   # Belgium (lon_min, lon_max, lat_min, lat_max)
PRIMARY_TYPES = {"GewoonLagerOnderwijs", "BuitengewoonLagerOnderwijs"}
SECONDARY_TYPES = {
    "VoltijdsGewoonSecundairOnderwijs",
    "BuitengewoonSecundairOnderwijs",
    "DeeltijdsBeroepssecundairOnderwijs",
    "Leertijd",
}
KEEP_TYPES = PRIMARY_TYPES | SECONDARY_TYPES


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(AGODI_URL, d / AGODI_FILE, refresh=refresh,
                 note=f"AGODI Discimus provisional enrolment by school and site ({SNAPSHOT})")
    for i, off in enumerate(WFS_OFFSETS):
        common.fetch(f"{WFS_BASE}{off}", d / f"poi_onderwijs_31370_{SNAPSHOT}_p{i}.geojson",
                     refresh=refresh, note=f"Digitaal Vlaanderen POI WFS Onderwijs page {i} (EPSG:31370)")


def _lcc2sp_inv(x: float, y: float, a: float, inv_f: float,
                lat0_d: float, lon0_d: float, lat1_d: float, lat2_d: float,
                x0: float, y0: float) -> tuple[float, float]:
    f = 1.0 / inv_f
    e2 = 2.0 * f - f * f
    e = math.sqrt(e2)

    def m_fn(phi: float) -> float:
        return math.cos(phi) / math.sqrt(1.0 - e2 * math.sin(phi) ** 2)

    def t_fn(phi: float) -> float:
        s = e * math.sin(phi)
        return math.tan(math.pi / 4.0 - phi / 2.0) / ((1.0 - s) / (1.0 + s)) ** (e / 2.0)

    p0, p1, p2 = map(math.radians, (lat0_d, lat1_d, lat2_d))
    l0 = math.radians(lon0_d)
    m1, m2 = m_fn(p1), m_fn(p2)
    t0, t1, t2 = t_fn(p0), t_fn(p1), t_fn(p2)
    n = (math.log(m1) - math.log(m2)) / (math.log(t1) - math.log(t2))
    big_f = m1 / (n * t1 ** n)
    r0 = a * big_f * t0 ** n
    dx = x - x0
    dy = r0 - (y - y0)
    r = math.copysign(math.hypot(dx, dy), n)
    theta = math.atan2(dx, dy)
    t = (r / (a * big_f)) ** (1.0 / n)
    phi = math.pi / 2.0 - 2.0 * math.atan(t)
    for _ in range(10):
        s = e * math.sin(phi)
        phi = math.pi / 2.0 - 2.0 * math.atan(t * ((1.0 - s) / (1.0 + s)) ** (e / 2.0))
    lam = l0 + theta / n
    return math.degrees(phi), math.degrees(lam)


def _bd72_to_wgs84(lat_d: float, lon_d: float) -> tuple[float, float]:
    """BD72 (Hayford 1924) -> WGS84 via EPSG:15929 7-parameter Helmert transform (<5 mm vs GDAL)."""
    a1, f1 = 6378388.0, 1.0 / 297.0
    a2, f2 = 6378137.0, 1.0 / 298.257223563
    e1_2 = 2.0 * f1 - f1 * f1
    e2_2 = 2.0 * f2 - f2 * f2
    p, l = math.radians(lat_d), math.radians(lon_d)
    big_n = a1 / math.sqrt(1.0 - e1_2 * math.sin(p) ** 2)
    x = big_n * math.cos(p) * math.cos(l)
    y = big_n * math.cos(p) * math.sin(l)
    z = big_n * (1.0 - e1_2) * math.sin(p)
    dx, dy, dz = -106.8686, 52.2978, -103.7239
    rx, ry, rz = [math.radians(v / 3600.0) for v in (0.3366, -0.4570, 1.8422)]
    sc = 1.0 - 1.2747e-6
    x2 = dx + sc * (x - rz * y + ry * z)
    y2 = dy + sc * (rz * x + y - rx * z)
    z2 = dz + sc * (-ry * x + rx * y + z)
    lon2 = math.atan2(y2, x2)
    hyp = math.hypot(x2, y2)
    lat2 = math.atan2(z2, hyp * (1.0 - e2_2))
    for _ in range(10):
        n2 = a2 / math.sqrt(1.0 - e2_2 * math.sin(lat2) ** 2)
        lat2 = math.atan2(z2 + e2_2 * n2 * math.sin(lat2), hyp)
    return math.degrees(lat2), math.degrees(lon2)


def lambert72_to_wgs84(x: float, y: float) -> tuple[float, float]:
    lat, lon = _lcc2sp_inv(x, y, 6378388.0, 297.0,
                           90.0, 4.367486666666666, 51.16666723333333, 49.8333339,
                           150000.013, 5400088.438)
    return _bd72_to_wgs84(lat, lon)


def lambert2008_to_wgs84(x: float, y: float) -> tuple[float, float]:
    return _lcc2sp_inv(x, y, 6378137.0, 298.257222101,
                       50.797815, 4.359215833333333, 49.833333333333336, 51.166666666666664,
                       649328.0, 665262.0)


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    con = duckdb.connect()

    # Load AGODI Discimus: distinct in-scope institution numbers with net and koepel.
    agodi = d / AGODI_FILE
    con.execute(f"CREATE TABLE ag AS SELECT * FROM read_csv('{agodi}', header=true, all_varchar=true)")
    ag_map: dict[str, tuple[str, str]] = {}
    for sn, net, koepel in con.execute("""
        SELECT trim(NUMMER_INSTELLING) AS sn,
               first(trim(NAAM_NET) ORDER BY NAAM_NET) AS net,
               first(coalesce(trim(NAAM_KOEPEL), '') ORDER BY NAAM_KOEPEL NULLS LAST) AS koepel
        FROM ag
        WHERE trim(NAAM_HOOFDSTRUCTUUR) NOT IN ('Gewoon kleuteronderwijs', 'Buitengewoon kleuteronderwijs')
        GROUP BY 1 ORDER BY 1
    """).fetchall():
        ag_map[sn] = (net, koepel)

    # Read POI WFS pages.
    feats = []
    seen_poids = set()
    for i in range(len(WFS_OFFSETS)):
        p = d / f"poi_onderwijs_31370_{SNAPSHOT}_p{i}.geojson"
        for f in json.loads(p.read_text(encoding="utf-8")).get("features", []):
            poid = f["properties"].get("POID")
            if poid not in seen_poids:
                seen_poids.add(poid)
                feats.append(f)

    kept_rows = []
    lon0, lon1, lat0, lat1 = BBOX
    for f in sorted(feats, key=lambda x: int(x["properties"].get("POID") or 0)):
        pr = f["properties"]
        poid = str(pr.get("POID") or "")
        ptype = (pr.get("POITYPE_NAAM") or "").strip()
        name = (pr.get("NAAM") or "").strip()
        m = re.search(r"[?&]sn=(\d+)", pr.get("LINK1") or "")
        sn = m.group(1) if m else ""

        if ptype not in KEEP_TYPES:
            log.add(src, f"{sn or poid}:{poid}", "register_out_of_scope", ptype or "(missing)")
            continue

        if sn not in ag_map:
            log.add(src, f"{sn or poid}:{poid}", "register_no_enrolment_or_admin_unit", f"{ptype}; {name}")
            continue

        coords = (f.get("geometry") or {}).get("coordinates")
        lat = lon = None
        if coords and len(coords) >= 2 and coords[0] is not None and coords[1] is not None:
            x, y = float(coords[0]), float(coords[1])
            if abs(x) < 1e-3 and abs(y) < 1e-3:
                lat = lon = None   # Lambert (0, 0) sentinel -> dropped by write_points
            elif 500000.0 <= x <= 850000.0 and 500000.0 <= y <= 800000.0:
                lat, lon = lambert2008_to_wgs84(x, y)
                log.add(src, f"{sn}:{poid}", "register_lambert2008_reprojected_flag",
                        f"EPSG:3812 ({x:.1f},{y:.1f}) -> ({lat:.5f},{lon:.5f})")
            else:
                lat, lon = lambert72_to_wgs84(x, y)

        if lat is not None and lon is not None and not (lon0 <= lon <= lon1 and lat0 <= lat <= lat1):
            log.add(src, f"{sn}:{poid}", "register_coordinates_outside_country", f"{lat:.6f},{lon:.6f}")
            continue

        net, koepel = ag_map[sn]
        mgmt_raw = f"{net}|{koepel}"
        kept_rows.append((int(poid), sn, name, ptype, mgmt_raw, lat, lon))

    # Collapse rows sharing the same site (~1 m) and management network/umbrella into one school site.
    con.execute("""CREATE TABLE k (poid BIGINT, sn VARCHAR, name VARCHAR, ptype VARCHAR, mgmt_raw VARCHAR,
                                   lat DOUBLE, lon DOUBLE)""")
    con.executemany("INSERT INTO k VALUES (?, ?, ?, ?, ?, ?, ?)", kept_rows)

    # Rows with missing coordinates stay uncollapsed (dropped cleanly by write_points).
    con.execute("""CREATE TABLE k_key AS SELECT *,
        CASE WHEN lat IS NULL OR lon IS NULL THEN 'nocoord:' || poid::VARCHAR
             ELSE round(lat, 5)::VARCHAR || ',' || round(lon, 5)::VARCHAR || '|' || mgmt_raw END AS site_key
        FROM k""")

    for sk, n, sns in con.execute("""SELECT site_key, count(*), string_agg(DISTINCT sn, '+' ORDER BY sn)
            FROM k_key GROUP BY 1 HAVING count(*) > 1 ORDER BY 1""").fetchall():
        log.add(src, sk, "register_collapsed_to_site", f"{n} rows collapsed (sn={sns})")

    prim_sql = ", ".join(f"'{t}'" for t in sorted(PRIMARY_TYPES))
    sec_sql = ", ".join(f"'{t}'" for t in sorted(SECONDARY_TYPES))
    con.execute(f"""CREATE TABLE s AS SELECT
            first(sn ORDER BY ptype, sn, poid) || '@' || first(poid ORDER BY ptype, sn, poid)::VARCHAR AS sid,
            first(name ORDER BY ptype, sn, poid) AS name,
            first(mgmt_raw ORDER BY mgmt_raw) AS mgmt_raw,
            CASE
                WHEN bool_or(ptype IN ({prim_sql})) AND bool_or(ptype IN ({sec_sql})) THEN 'multiple'
                WHEN bool_or(ptype IN ({prim_sql})) THEN 'primary'
                WHEN bool_or(ptype IN ({sec_sql})) THEN 'secondary'
                ELSE 'unknown'
            END AS level,
            first(lat ORDER BY poid) AS lat,
            first(lon ORDER BY poid) AS lon
        FROM k_key GROUP BY site_key""")

    xw = load_crosswalk(src)
    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    for val, n in con.execute("""SELECT coalesce(mgmt_raw, '(missing)'), count(*) FROM s
            WHERE mgmt_raw IS NULL OR mgmt_raw NOT IN (SELECT value FROM xw) GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, val, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")

    con.execute(f"""CREATE TABLE reg AS SELECT
            '{src}' AS source, s.sid AS source_id, '{META['country_iso3']}' AS country_iso3,
            s.lat, s.lon, s.level, s.mgmt_raw AS mgmt_type_raw, coalesce(xw.mgmt_type, 'unknown') AS mgmt_type,
            {META['reference_year']}::INTEGER AS year, nullif(s.name, '') AS name,
            coalesce(xw.grp, 'unknown') AS "group"
        FROM s LEFT JOIN xw ON s.mgmt_raw = xw.value
        ORDER BY source_id""")
    stats = write_points(con, "reg", META, log)
    con.close()
    return stats
