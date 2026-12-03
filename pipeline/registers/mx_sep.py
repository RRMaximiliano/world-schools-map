"""Mexico: SEP Catálogo de Centros de Trabajo (CCT), the open-data extract published through SIGED.

The catalogue has one row per work centre (CCT): schools, but also supervisions, libraries, offices and support
units, and a school building often hosts several CCTs (one per level and shift). Active CCTs of type ESCUELA at
primaria, secundaria, media superior and CAM (special-education school) are kept and collapsed to one row per
building and control (public/private). Preescolar and inicial CCTs are folded into a kept building, or dropped
when the building has nothing else.
"""
from __future__ import annotations

import base64
import io
import json
import os
import ssl
import time
import zipfile

import certifi
import duckdb

from common import DropLog, fetch as _fetch
from registers import load_crosswalk, raw_dir, write_points

API = "https://api.siged.sep.gob.mx/CoreServices/servicios/archivo/buscarArchivos/grupo=CCTS&id="
PARTS = {4: "states 01-16 (part 1/2)", 3: "states 17-32 (part 2/2)", 5: "data dictionary (XLSX)"}
# The API server sends only its leaf certificate, so Python cannot build the chain to a trusted root. fetch() adds
# the missing intermediate (from the leaf's Authority Information Access URL) to certifi's roots; verification stays
# on, so the chain must still end at a root certifi trusts (Sectigo Public Server Authentication Root R46).
INTERMEDIATE = "http://crt.sectigo.com/EntrustOVTLSIssuingRSACA2.crt"

META = {
    "source": "mx_sep",
    "country_iso3": "MEX",
    "name": "Catálogo de Centros de Trabajo (CCT)",
    "publisher": "Secretaría de Educación Pública (SEP), Sistema de Información y Gestión Educativa (SIGED)",
    "url": "https://www.siged.sep.gob.mx/SIGED/datos_abiertos.html",
    "download_urls": [API + str(i) for i in PARTS] + [INTERMEDIATE],
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2026,
    "notes": "Active CCTs of type ESCUELA at primaria, secundaria, media superior and CAM (special education), "
             "collapsed to one point per building (INMUEBLE_CV_INMUEBLE) and control; USAER support units, "
             "preescolar/inicial-only buildings, superior, job training and offices are dropped, and private "
             "schools stay private_unspecified because the SUBSIDIO subcontrol is not used.",
}

# Levels kept as schools (TIPONIVELSUB_C_SERVICION2) -> output level; order is the main-CCT priority.
CORE = {"PRIMARIA": "primary", "SECUNDARIA": "secondary", "MEDIA SUPERIOR": "secondary", "CAM": None}
# Pre-primary levels: folded into a building that has a kept level, otherwise dropped.
PRE = ("PREESCOLAR", "INICIAL")


def _json_path(i: int):
    return raw_dir(META) / f"siged_ccts_id{i}.json"


def _payload(i: int) -> dict:
    """The single file record in a SIGED response; raises if the response is not a complete file."""
    with open(_json_path(i), encoding="utf-8") as f:
        rec = json.load(f)["datos"][0]
    assert rec.get("base64") and rec.get("name"), f"SIGED id={i}: response has no file"
    return rec


def _ca_bundle(refresh: bool):
    d = raw_dir(META)
    der = _fetch(INTERMEDIATE, d / "EntrustOVTLSIssuingRSACA2.crt", refresh=refresh,
                 note="TLS intermediate certificate the SIGED API server does not send")
    bundle = d / "extract" / "ca_bundle.pem"
    bundle.parent.mkdir(parents=True, exist_ok=True)
    bundle.write_text(open(certifi.where(), encoding="utf-8").read() + "\n" + ssl.DER_cert_to_PEM_cert(der.read_bytes()))
    return bundle


def fetch(refresh: bool) -> None:
    old = os.environ.get("REQUESTS_CA_BUNDLE")
    os.environ["REQUESTS_CA_BUNDLE"] = str(_ca_bundle(refresh))
    try:
        _fetch_parts(refresh)
    finally:
        if old is None:
            os.environ.pop("REQUESTS_CA_BUNDLE", None)
        else:
            os.environ["REQUESTS_CA_BUNDLE"] = old


def _fetch_parts(refresh: bool) -> None:
    # The SIGED API is intermittent: it sometimes drops the connection, hangs, or answers 200 without the file.
    # Retry each part until the cached JSON holds a decodable file.
    for i, what in PARTS.items():
        for attempt in range(1, 7):
            try:
                _fetch(API + str(i), _json_path(i), refresh=refresh or attempt > 1, timeout=600, tries=3,
                       headers={"Accept": "application/json"}, note=f"SIGED CCTS id={i}: {what}")
                rec = _payload(i)
                base64.b64decode(rec["base64"], validate=True)
                print(f"  SIGED id={i}: {rec['name']} fileUpdate={rec.get('fileUpdate')}")
                break
            except Exception as e:  # noqa: BLE001 - incomplete response: refetch
                print(f"  SIGED id={i} attempt {attempt}/6 unusable: {e}")
                if attempt == 6:
                    raise
                time.sleep(15 * attempt)


def _extract_csv(i: int):
    rec = _payload(i)
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(rec["base64"]))) as z:
        members = [m for m in z.namelist() if m.lower().endswith(".csv")]
        assert len(members) == 1, f"SIGED id={i}: expected one CSV, found {members}"
        out = raw_dir(META) / "extract" / members[0]
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(z.read(members[0]))
    return out


def build(log: DropLog) -> dict:
    src = META["source"]
    xw = load_crosswalk(src)
    files = [str(_extract_csv(i)) for i in (4, 3)]
    con = duckdb.connect()
    # The CSVs are Latin-1; read every field as text so keys keep their leading zeros.
    con.execute(f"""CREATE TABLE cct AS SELECT
            trim(CV_CCT) AS cct, trim(C_NOMBRE) AS name, trim(C_TIPO) AS c_tipo, trim(C_ESTATUS) AS estatus,
            trim(C_MOTIVO) AS motivo, nullif(trim(INMUEBLE_CV_INMUEBLE), '') AS inmueble,
            TRY_CAST(INMUEBLE_LATITUD AS DOUBLE) AS lat, TRY_CAST(INMUEBLE_LONGITUD AS DOUBLE) AS lon,
            SOSTENIMIENTO_C_CONTROL AS control, trim(TIPONIVELSUB_C_SERVICION1) AS n1,
            trim(TIPONIVELSUB_C_SERVICION2) AS n2
        FROM read_csv({files}, header=true, all_varchar=true, encoding='latin-1', union_by_name=true)""")
    n_in, n_ids = con.execute("SELECT count(*), count(DISTINCT cct) FROM cct").fetchone()
    assert n_in == n_ids, f"{src}: CV_CCT is not unique ({n_in} rows, {n_ids} keys)"

    core_case = " ".join(f"WHEN '{k}' THEN {i}" for i, k in enumerate(CORE))
    lvl_case = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in CORE.items() if v)
    con.execute(f"""CREATE TABLE svc AS SELECT *,
            CASE WHEN estatus IS DISTINCT FROM 'ACTIVO' THEN 'inactive'
                 WHEN c_tipo = 'ESCUELA' AND n2 IN ({', '.join(f"'{k}'" for k in CORE)}) THEN 'core'
                 -- Upper-secondary campus records (decision 2026-12-03, DECISIONS.md): kept as school sites; where
                 -- they share a building with an ESCUELA of the same control they collapse into it.
                 WHEN c_tipo = 'PLANTEL (MEDIA SUPERIOR)' THEN 'core'
                 WHEN c_tipo = 'ESCUELA' AND n2 IN ({', '.join(f"'{k}'" for k in PRE)}) THEN 'pre'
                 ELSE 'out' END AS kind,
            CASE n2 {core_case} ELSE 99 END AS prio,
            CASE WHEN c_tipo = 'PLANTEL (MEDIA SUPERIOR)' THEN 'secondary' ELSE CASE n2 {lvl_case} ELSE NULL END END AS lvl,
            CASE WHEN inmueble IS NOT NULL THEN 'inm:' || inmueble ELSE 'cct:' || cct END
                || '|' || coalesce(control, '') AS site
        FROM cct""")
    for cct, estatus, motivo in con.execute(
            "SELECT cct, estatus, motivo FROM svc WHERE kind = 'inactive' ORDER BY cct").fetchall():
        log.add(src, cct, "register_inactive", f"C_ESTATUS={estatus}" + (f"; {motivo}" if motivo else ""))
    for cct, t, n1, n2 in con.execute(
            "SELECT cct, c_tipo, n1, n2 FROM svc WHERE kind = 'out' ORDER BY cct").fetchall():
        log.add(src, cct, "register_out_of_scope", f"{t}|{n1 or ''}|{n2 or ''}")

    # Buildings with at least one kept level; pre-primary CCTs elsewhere are pre-primary-only buildings.
    con.execute("CREATE TABLE kept_sites AS SELECT DISTINCT site FROM svc WHERE kind = 'core'")
    for cct, n2 in con.execute("""SELECT cct, n2 FROM svc WHERE kind = 'pre'
            AND site NOT IN (SELECT site FROM kept_sites) ORDER BY cct""").fetchall():
        log.add(src, cct, "register_out_of_scope", f"ESCUELA|{n2}-only building")

    con.execute("""CREATE TABLE members AS SELECT *,
            row_number() OVER (PARTITION BY site ORDER BY (kind <> 'core'), prio, cct) AS rk_main,
            row_number() OVER (PARTITION BY site ORDER BY (lat IS NULL OR lon IS NULL OR (lat = 0 AND lon = 0)),
                               (kind <> 'core'), prio, cct) AS rk_xy
        FROM svc WHERE kind IN ('core', 'pre') AND site IN (SELECT site FROM kept_sites)""")
    for cct, site in con.execute("SELECT cct, site FROM members WHERE rk_main > 1 ORDER BY cct").fetchall():
        log.add(src, cct, "register_collapsed_to_site", site)

    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    con.execute(f"""CREATE TABLE pts AS
        WITH lv AS (
            SELECT site, count(DISTINCT lvl) AS n_lvl, min(lvl) AS one_lvl FROM members GROUP BY site
        )
        SELECT '{src}' AS source, m.site AS source_id, '{META["country_iso3"]}' AS country_iso3,
               xy.lat, xy.lon,
               CASE WHEN lv.n_lvl > 1 THEN 'multiple' WHEN lv.n_lvl = 1 THEN lv.one_lvl ELSE 'unknown' END AS level,
               coalesce(m.control, '') AS mgmt_type_raw, coalesce(x.mgmt_type, 'unknown') AS mgmt_type,
               {META["reference_year"]}::INTEGER AS year, m.name, coalesce(x.grp, 'unknown') AS "group"
        FROM members m
        JOIN members xy ON xy.site = m.site AND xy.rk_xy = 1
        JOIN lv ON lv.site = m.site
        LEFT JOIN xw x ON x.value = coalesce(m.control, '')
        WHERE m.rk_main = 1
        ORDER BY m.site""")
    for raw, n in con.execute("""SELECT mgmt_type_raw, count(*) FROM pts
            WHERE mgmt_type_raw NOT IN (SELECT value FROM xw) GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, raw, "register_unmapped_management_value_flag", f"{n} sites")
    stats = write_points(con, "pts", META, log)
    stats["n_cct_rows"] = n_in
    stats["by_level"] = dict(con.execute("SELECT level, count(*) FROM _ok GROUP BY 1 ORDER BY 2 DESC").fetchall())
    con.close()
    return stats
