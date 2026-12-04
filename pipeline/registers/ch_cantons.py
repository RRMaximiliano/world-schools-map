"""Switzerland: combined cantonal open school point registers (6 cantons: BE, BL, BS, GE, JU, ZH).

Switzerland has no national open school-level register (cantons run schooling). This module combines the open
georeferenced official school layers published on opendata.swiss and cantonal geoportals for 6 of 26 cantons:
1. Bern (BE): Canton Bern OEVSCHUL GeoPackage (public Volksschulen; terms_open).
2. Basel-Landschaft (BL): data.bl.ch datasets 11150 (public primary/secondary) and 11160 (private schools; terms_by).
3. Basel-Stadt (BS): api.geo.bs.ch SSBA (Gemeinde Basel public schools, polygon centroids) and data.bs.ch 100030
   (Riehen & Bettingen public schools; terms_by).
4. Genève (GE): SITG DIP GeoJSON zips (public primary, Cycles d'orientation, Collèges, Écoles de commerce, Écoles de
   culture générale, and Centres de formation professionnelle; terms_open).
5. Jura (JU): geo.jura.ch SEN_17_04 GeoPackage (public primary, secondary and CEJEF upper-secondary; terms_by).
6. Zürich (ZH): Canton Zürich OGDZHWFS (public cantonal Sek II schools; terms_open) and Stadt Zürich Schulanlagen
   WFS (public municipal Volksschulen and Sonderschulen in the City of Zürich; terms_open).

Partial coverage: META["coverage"] marks the 6 cantons and notes that private schools are covered only in BL, so
unmatched OpenStreetMap schools (private schools elsewhere and all schools in the remaining 20 cantons) are not
flagged as missing from the register.

Coordinate conversion: Bern, Jura and Canton Zürich Sek II come in Swiss LV95 (EPSG:2056) and are converted to WGS84
using Swisstopo's official approximate formula (<1 m accuracy across Switzerland).
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import zipfile

import duckdb
import pyogrio
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

SNAPSHOT = "2026-12-03"
URLS = {
    "be_gpkg": "https://geofiles.be.ch/geoportal/pub/download/OEVSCHUL/oevschul.gpkg.zip",
    "bl_pub": "https://data.bl.ch/api/v2/catalog/datasets/11150/exports/geojson",
    "bl_priv": "https://data.bl.ch/api/v2/catalog/datasets/11160/exports/geojson",
    "bs_basel": "https://api.geo.bs.ch/stac/v1/download/SSBA/latest/geojson",
    "bs_riebet": "https://data.bs.ch/api/v2/catalog/datasets/100030/exports/geojson",
    "ge_prim": "https://extract.sitg.ge.ch/files/DIP_ECOLES_PRIMAIRE-geojson.zip",
    "ge_co": "https://extract.sitg.ge.ch/files/DIP_CYCLES_ORIENTATION-geojson.zip",
    "ge_col": "https://extract.sitg.ge.ch/files/DIP_COLLEGES-geojson.zip",
    "ge_comm": "https://extract.sitg.ge.ch/files/DIP_ECOLES_COMMERCE-geojson.zip",
    "ge_ecg": "https://extract.sitg.ge.ch/files/DIP_ECOLES_CULTURE_GENERALE-geojson.zip",
    "ge_fp": "https://extract.sitg.ge.ch/files/DIP_FORMATION_PROFESSIONNELLE-geojson.zip",
    "ju_zip": "https://geo.jura.ch/geodonnees/donnees/SEN_17_04_Installations_et_cercles_scolaires.zip",
    "zh_sekii": ("https://maps.zh.ch/wfs/OGDZHWFS?service=WFS&version=2.0.0&request=GetFeature"
                 "&typeName=ms:ogd-0600_giszhpub_mba_sekii_schulen_p"
                 "&outputFormat=application/json;%20subtype=geojson"),
    "zh_stadt_volk": ("https://www.ogd.stadt-zuerich.ch/wfs/geoportal/Schulanlagen"
                      "?service=WFS&version=1.1.0&request=GetFeature"
                      "&typeName=poi_volksschule_view&outputFormat=GeoJSON"),
    "zh_stadt_sond": ("https://www.ogd.stadt-zuerich.ch/wfs/geoportal/Schulanlagen"
                      "?service=WFS&version=1.1.0&request=GetFeature"
                      "&typeName=poi_sonderschule_view&outputFormat=GeoJSON"),
}
FILES = {
    "be_gpkg": f"be_oevschul_{SNAPSHOT}.gpkg.zip",
    "bl_pub": f"bl_11150_pub_{SNAPSHOT}.geojson",
    "bl_priv": f"bl_11160_priv_{SNAPSHOT}.geojson",
    "bs_basel": f"bs_ssba_{SNAPSHOT}.zip",
    "bs_riebet": f"bs_100030_riebet_{SNAPSHOT}.geojson",
    "ge_prim": f"ge_dip_ecoles_primaire_{SNAPSHOT}.zip",
    "ge_co": f"ge_dip_cycles_orientation_{SNAPSHOT}.zip",
    "ge_col": f"ge_dip_colleges_{SNAPSHOT}.zip",
    "ge_comm": f"ge_dip_ecoles_commerce_{SNAPSHOT}.zip",
    "ge_ecg": f"ge_dip_ecoles_culture_generale_{SNAPSHOT}.zip",
    "ge_fp": f"ge_dip_formation_professionnelle_{SNAPSHOT}.zip",
    "ju_zip": f"ju_sen_17_04_{SNAPSHOT}.zip",
    "zh_sekii": f"zh_canton_sekii_{SNAPSHOT}.geojson",
    "zh_stadt_volk": f"zh_stadt_volksschule_{SNAPSHOT}.geojson",
    "zh_stadt_sond": f"zh_stadt_sonderschule_{SNAPSHOT}.geojson",
}

META = {
    "source": "ch_cantons",
    "country_iso3": "CHE",
    "public_only": True,   # lists public schools only, or mostly (see DECISIONS.md)
    "name": "Cantonal open school registers (BE, BL, BS, GE, JU, ZH)",
    "publisher": "Cantonal geoportal and open-data offices via opendata.swiss (BE, BL, BS, GE, JU, ZH / Stadt Zürich)",
    "url": "https://opendata.swiss/",
    "download_urls": list(URLS.values()),
    "licence": "opendata.swiss terms_open (BE, GE, ZH) and terms_by / CC BY equivalent (BL, BS, JU)",
    "licence_url": "https://opendata.swiss/en/terms-of-use",
    "reference_year": 2026,
    "coverage": "the cantons of Bern, Basel-Landschaft, Basel-Stadt, Geneva, Jura and Zürich (public schools, and private schools in Basel-Landschaft)",
    "notes": ("Partial coverage of Switzerland: combines open georeferenced cantonal school layers for Bern "
              "(public Volksschulen), Basel-Landschaft (public primary/lower-secondary and private schools), "
              "Basel-Stadt (public schools in Basel, Riehen and Bettingen), Genève (public primary, lower/upper "
              "secondary and vocational schools), Jura (public primary, secondary and CEJEF upper-secondary), "
              "Canton Zürich (public cantonal Sek II) and Stadt Zürich (public municipal Volksschulen and "
              "Sonderschulen). Kindergartens, music schools, daycare (Tagesstruktur), adult and tertiary units "
              "are dropped."),
}

BBOX = (5.8, 10.6, 45.7, 47.9)   # Switzerland (lon_min, lon_max, lat_min, lat_max)
JU_DROP_WORDS = ("haute ecole", "hes-so", "hep-bejune", "he-arc", "ecole superieure", "école supérieure",
                 "mediatheque", "médiathèque", "formation emploi", "avenir formation")


def lv95_to_wgs84(e: float, n: float) -> tuple[float, float]:
    """Swisstopo official approximate formula LV95 (EPSG:2056) -> WGS84 (lat, lon) degrees (<1 m)."""
    y = (e - 2600000.0) / 1000000.0
    x = (n - 1200000.0) / 1000000.0
    lon = (2.6779094 + 4.728982 * y + 0.791484 * y * x + 0.1306 * y * x * x - 0.0436 * y ** 3) * 100.0 / 36.0
    lat = (16.9023892 + 3.238272 * x - 0.270978 * y * y - 0.002528 * x * x
           - 0.0447 * y * y * x - 0.0140 * x ** 3) * 100.0 / 36.0
    return lat, lon


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for key, url in URLS.items():
        common.fetch(url, d / FILES[key], refresh=refresh, note=f"Switzerland {key} ({SNAPSHOT})")


def _read_zip_geojson(path) -> list[dict]:
    with zipfile.ZipFile(path) as zf:
        gj = sorted(n for n in zf.namelist() if n.endswith(".geojson"))
        assert gj, f"ch_cantons: no .geojson in {path}"
        return json.loads(zf.read(gj[0]).decode("utf-8")).get("features", [])


def _is_kg_only_name(name: str) -> bool:
    low = (name or "").lower()
    if not any(w in low for w in ("kindergarten", "kiga", "ecole enfantine", "école enfantine", "kg ")):
        return False
    # Keep combined sites whose name explicitly includes primary/secondary/schoolhouse/Basisstufe.
    return not any(w in low for w in ("schulhaus", "primar", "sekundar", "real", "basisstufe", "osz",
                                      "schulanlage", "schule ", "ecole primaire", "école primaire"))


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    rows: list[tuple] = []   # (sid, name, level, mgmt_raw, lat, lon)

    # 1. Canton Bern (OEVSCHUL.gpkg)
    with zipfile.ZipFile(d / FILES["be_gpkg"]) as zf:
        with tempfile.NamedTemporaryFile(suffix=".gpkg", delete=False) as tf:
            tf.write(zf.read("OEVSCHUL.gpkg"))
            tpath = tf.name
    try:
        # Read school unit (soe) level booleans keyed by soekey
        m_soe, _, _, f_soe = pyogrio.raw.read(tpath, layer="geodb.oevschul_soe_vw", read_geometry=False)
        cols_soe = list(m_soe["fields"])
        soe_map: dict[int, dict[str, bool]] = {}
        for i in range(len(f_soe[0])):
            sk = f_soe[cols_soe.index("soekey")][i]
            if sk is None:
                continue
            soe_map[int(sk)] = {
                "kg": str(f_soe[cols_soe.index("kindergart")][i]).upper() == "TRUE",
                "p": (str(f_soe[cols_soe.index("primschul")][i]).upper() == "TRUE"
                      or str(f_soe[cols_soe.index("basisstufe")][i]).upper() == "TRUE"
                      or str(f_soe[cols_soe.index("cycleelem")][i]).upper() == "TRUE"),
                "s": (str(f_soe[cols_soe.index("sekschul")][i]).upper() == "TRUE"
                      or str(f_soe[cols_soe.index("realschul")][i]).upper() == "TRUE"),
            }
        m_sto, _, g_sto, f_sto = pyogrio.raw.read(tpath, layer="geodb.oevschul_schulsto_vw")
        cols_sto = list(m_sto["fields"])
        geoms_sto = shapely.from_wkb(g_sto)
        for i in range(len(f_sto[0])):
            oid = int(f_sto[cols_sto.index("objectid")][i])
            stokey = f_sto[cols_sto.index("stokey")][i]
            soekey = f_sto[cols_sto.index("soekey")][i]
            name = str(f_sto[cols_sto.index("stoname")][i] or "").strip()
            sid = f"BE:{stokey or oid}:{oid}"
            info = soe_map.get(int(soekey)) if soekey is not None else None
            if _is_kg_only_name(name) or (info and info["kg"] and not info["p"] and not info["s"]):
                log.add(src, sid, "register_out_of_scope", f"BE kindergarten only: {name}")
                continue
            if info and info["p"] and info["s"]:
                lvl = "multiple"
            elif info and info["p"]:
                lvl = "primary"
            elif info and info["s"]:
                lvl = "secondary"
            else:
                lvl = "unknown"
            gm = geoms_sto[i]
            if gm is None or gm.is_empty:
                lat = lon = None
            else:
                pt = gm.centroid
                lat, lon = lv95_to_wgs84(float(pt.x), float(pt.y))
            rows.append((sid, name, lvl, "BE_public_volksschule", lat, lon))
    finally:
        os.unlink(tpath)

    # 2. Canton Basel-Landschaft (11150 public + 11160 private)
    bl_pub = json.loads((d / FILES["bl_pub"]).read_text(encoding="utf-8")).get("features", [])
    for f in bl_pub:
        pr = f["properties"]
        code = str(pr.get("schule_code") or "").strip()
        kat = (pr.get("kategorie") or "").strip()
        name = (pr.get("schule_name") or "").strip()
        sid = f"BL:pub:{code}"
        if kat == "Musikschule":
            log.add(src, sid, "register_out_of_scope", f"BL Musikschule: {name}")
            continue
        lvl = "primary" if kat == "Primarstufe" else ("secondary" if "Sekundar" in kat else "unknown")
        coords = (f.get("geometry") or {}).get("coordinates")
        lat, lon = (float(coords[1]), float(coords[0])) if coords else (None, None)
        rows.append((sid, name, lvl, "BL_public", lat, lon))

    bl_priv = json.loads((d / FILES["bl_priv"]).read_text(encoding="utf-8")).get("features", [])
    for f in bl_priv:
        pr = f["properties"]
        code = str(pr.get("schule_code") or "").strip()
        stufe = (pr.get("schulstufe") or "").strip()
        name = (pr.get("schule_name") or "").strip()
        sid = f"BL:priv:{code}"
        if stufe.lower() == "kindergarten":
            log.add(src, sid, "register_out_of_scope", f"BL private kindergarten only: {name}")
            continue
        has_p = "primar" in stufe.lower()
        has_s = "sekundar" in stufe.lower()
        lvl = "multiple" if (has_p and has_s) else ("primary" if has_p else ("secondary" if has_s else "unknown"))
        coords = (f.get("geometry") or {}).get("coordinates")
        lat, lon = (float(coords[1]), float(coords[0])) if coords else (None, None)
        rows.append((sid, name, lvl, "BL_private", lat, lon))

    # 3. Canton Basel-Stadt (Gemeinde Basel SSBA flaeche centroids + Riehen/Bettingen 100030)
    with zipfile.ZipFile(d / FILES["bs_basel"]) as zf:
        bs_feats = json.loads(zf.read("flaeche.geojson").decode("utf-8")).get("features", [])
    for idx, f in enumerate(bs_feats):
        pr = f["properties"]
        typ = (pr.get("Schultyp") or "").strip()
        name = (pr.get("Standort") or "").strip()
        sid = f"BS:basel:{idx:04d}"
        if typ == "Kindergarten":
            log.add(src, sid, "register_out_of_scope", f"BS Kindergarten: {name}")
            continue
        if typ == "Primarschule":
            lvl = "primary"
        elif typ in ("Sekundarschule", "Gymnasium", "Allgemeine Gewerbeschule", "Berufsfachschule",
                     "Schule für Gestaltung", "Fachmaturitätsschule", "Zentrum für Brückenangebote",
                     "Berufsfachschule/Schule für Gestaltung", "WMS / IMS"):
            lvl = "secondary"
        else:
            lvl = "unknown"
        geom = f.get("geometry")
        if geom:
            pt = shapely.geometry.shape(geom).centroid
            lat, lon = float(pt.y), float(pt.x)
        else:
            lat = lon = None
        rows.append((sid, name, lvl, "BS_public", lat, lon))

    bs_rb = json.loads((d / FILES["bs_riebet"]).read_text(encoding="utf-8")).get("features", [])
    for f in bs_rb:
        pr = f["properties"]
        typ = (pr.get("typ") or "").strip()
        name = (pr.get("name") or pr.get("standort") or "").strip()
        sid = f"BS:rb:{pr.get('id_schule')}"
        if typ in ("Kindergarten", "Tagesstruktur"):
            log.add(src, sid, "register_out_of_scope", f"BS Riehen/Bettingen {typ}: {name}")
            continue
        lvl = "primary" if typ == "Primarschule" else "secondary"
        coords = (f.get("geometry") or {}).get("coordinates")
        lat, lon = (float(coords[1]), float(coords[0])) if coords else (None, None)
        rows.append((sid, name, lvl, "BS_public", lat, lon))

    # 4. Canton Genève (6 SITG DIP layers)
    for key, lvl in (("ge_prim", "primary"), ("ge_co", "secondary"), ("ge_col", "secondary"),
                     ("ge_comm", "secondary"), ("ge_ecg", "secondary"), ("ge_fp", "secondary")):
        for f in _read_zip_geojson(d / FILES[key]):
            pr = f["properties"]
            oid = pr.get("OBJECTID")
            code = pr.get("CODE_ETABLISSEMENT") or oid
            name = (pr.get("NOM_ETABLISSEMENT") or "").strip()
            ordre = (pr.get("NOM_ORDRE_ENSEIGNEMENT") or "").strip()
            typ = (pr.get("TYPE_ETABLISSEMENT") or "").strip()
            sid = f"GE:{key}:{code}:{oid}"
            if ordre == "HES" or "haute école" in typ.lower() or "haute ecole" in typ.lower():
                log.add(src, sid, "register_out_of_scope", f"GE tertiary ({ordre}/{typ}): {name}")
                continue
            coords = (f.get("geometry") or {}).get("coordinates")
            lat, lon = (float(coords[1]), float(coords[0])) if coords else (None, None)
            rows.append((sid, name, lvl, "GE_public", lat, lon))

    # 5. Canton Jura (SEN_17_04 donnees.gpkg)
    with zipfile.ZipFile(d / FILES["ju_zip"]) as zf:
        with tempfile.NamedTemporaryFile(suffix=".gpkg", delete=False) as tf:
            tf.write(zf.read("SEN_17_04_Installations_et_cercles_scolaires/donnees.gpkg"))
            tpath = tf.name
    try:
        m_ju, _, g_ju, f_ju = pyogrio.raw.read(tpath, layer="rcju_autre.sen_17_04_installations_scolaires")
        cols_ju = list(m_ju["fields"])
        geoms_ju = shapely.from_wkb(g_ju)
        for i in range(len(f_ju[0])):
            oid = int(f_ju[cols_ju.index("objectid")][i])
            name = str(f_ju[cols_ju.index("nom")][i] or "").strip()
            typ = str(f_ju[cols_ju.index("type")][i] or "").strip()
            sid = f"JU:{oid}"
            low = name.lower()
            if any(w in low for w in JU_DROP_WORDS):
                log.add(src, sid, "register_out_of_scope", f"JU tertiary/adult/non-school: {name}")
                continue
            lvl = "primary" if typ == "Ecole primaire" else "secondary"
            gm = geoms_ju[i]
            if gm is None or gm.is_empty:
                lat = lon = None
            else:
                pt = gm.centroid
                lat, lon = lv95_to_wgs84(float(pt.x), float(pt.y))
            rows.append((sid, name, lvl, "JU_public", lat, lon))
    finally:
        os.unlink(tpath)

    # 6. Canton Zürich Sek II + Stadt Zürich Volksschule & Sonderschule
    zh_sek = json.loads((d / FILES["zh_sekii"]).read_text(encoding="utf-8")).get("features", [])
    for f in zh_sek:
        pr = f["properties"]
        oid = pr.get("geodb_oid")
        name = (pr.get("schule_name") or "").strip()
        sid = f"ZH:sekii:{pr.get('schule_id')}:{oid}"
        coords = (f.get("geometry") or {}).get("coordinates")
        lat, lon = lv95_to_wgs84(float(coords[0]), float(coords[1])) if coords else (None, None)
        rows.append((sid, name, "secondary", "ZH_public_canton_sekii", lat, lon))

    for key, lvl in (("zh_stadt_volk", "multiple"), ("zh_stadt_sond", "unknown")):
        feats = json.loads((d / FILES[key]).read_text(encoding="utf-8")).get("features", [])
        for f in feats:
            pr = f["properties"]
            oid = pr.get("objectid") or pr.get("poi_id") or f.get("id")
            name = (pr.get("name") or pr.get("einheit") or pr.get("da") or "").strip()
            sid = f"ZH:{key}:{oid}"
            coords = (f.get("geometry") or {}).get("coordinates")
            lat, lon = (float(coords[1]), float(coords[0])) if coords else (None, None)
            rows.append((sid, name, lvl, "ZH_public_stadt", lat, lon))

    con = duckdb.connect()
    con.execute("CREATE TABLE raw (sid VARCHAR, name VARCHAR, level VARCHAR, mgmt_raw VARCHAR, lat DOUBLE, lon DOUBLE)")
    con.executemany("INSERT INTO raw VALUES (?, ?, ?, ?, ?, ?)", rows)

    lon0, lon1, lat0, lat1 = BBOX
    outside = f"""lat IS NOT NULL AND lon IS NOT NULL AND NOT (abs(lat) < 1e-6 AND abs(lon) < 1e-6)
        AND NOT (lon BETWEEN {lon0} AND {lon1} AND lat BETWEEN {lat0} AND {lat1})"""
    for sid, lat, lon in con.execute(f"SELECT sid, lat, lon FROM raw WHERE {outside} ORDER BY sid").fetchall():
        log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
    con.execute(f"CREATE TABLE s0 AS SELECT * FROM raw WHERE NOT ({outside})")

    # Collapse rows sharing exact coordinates (~1 m) and management class (e.g. multi-building/multi-level records).
    con.execute("""CREATE TABLE s_key AS SELECT *,
        CASE WHEN lat IS NULL OR lon IS NULL THEN 'nocoord:' || sid
             ELSE round(lat, 5)::VARCHAR || ',' || round(lon, 5)::VARCHAR || '|' || mgmt_raw END AS site_key
        FROM s0""")
    for sk, n, sids in con.execute("""SELECT site_key, count(*), string_agg(sid, '+' ORDER BY sid)
            FROM s_key GROUP BY 1 HAVING count(*) > 1 ORDER BY 1""").fetchall():
        log.add(src, sk, "register_collapsed_to_site", f"{n} rows collapsed ({sids})")

    con.execute("""CREATE TABLE s AS SELECT
            first(sid ORDER BY sid) AS sid,
            first(name ORDER BY sid) AS name,
            first(mgmt_raw ORDER BY sid) AS mgmt_raw,
            CASE
                WHEN bool_or(level = 'multiple') OR (bool_or(level = 'primary') AND bool_or(level = 'secondary')) THEN 'multiple'
                WHEN bool_or(level = 'primary') THEN 'primary'
                WHEN bool_or(level = 'secondary') THEN 'secondary'
                ELSE 'unknown'
            END AS level,
            first(lat ORDER BY sid) AS lat,
            first(lon ORDER BY sid) AS lon
        FROM s_key GROUP BY site_key""")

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
