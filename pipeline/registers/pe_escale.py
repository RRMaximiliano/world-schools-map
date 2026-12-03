"""Peru: MINEDU ESCALE Padrón de Servicios Educativos (weekly release).

The padrón has one row per educational service (código modular + anexo): one level of one institution, so a school
building (CODLOCAL, local educativo) usually carries several rows. Active, in-person (escolarizada) services at
primaria, secundaria and básica especial are kept and collapsed to one row per CODLOCAL; inicial services are folded
into a kept local, or dropped when the local has no other kept level.
"""
from __future__ import annotations

import csv
import math
import re
import zipfile

import duckdb
import pyogrio.raw
import requests

from common import USER_AGENT, DropLog, fetch as _fetch
from registers import load_crosswalk, raw_dir, write_points

FOLDER = "https://escale.minedu.gob.pe/uee/-/document_library_display/GMv7/view/958881"
DOC_BASE = "https://escale.minedu.gob.pe/documents/10156/958881/"
PINNED = "Padron_web_20261125.zip"  # newest listed on FOLDER on 2026-12-03 ("actualizada al 25-11-2026")

META = {
    "source": "pe_escale",
    "country_iso3": "PER",
    "name": "Padrón de Servicios Educativos (Padron_web)",
    "publisher": "Ministerio de Educación del Perú (MINEDU), Unidad de Estadística, ESCALE",
    "url": FOLDER,
    "download_urls": [DOC_BASE + PINNED],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "notes": "Active escolarizada services at primaria, secundaria and básica especial, collapsed to one point per "
             "local educativo (CODLOCAL), with inicial services folded into those locales; inicial-only locales, "
             "adult (básica alternativa), CETPRO and higher education are dropped. Coordinates are reported by "
             "DRE/UGEL offices, and MINEDU states no licence for the file.",
}

# NIV_MOD codes kept as schools -> output level (None: special education, no primary/secondary split).
# Dict order is the priority for choosing the service that names the site.
CORE = {"B0": "primary", "F0": "secondary", "E2": "primary", "E0": None, "E1": None}
PRE = ("A1", "A2", "A3")  # inicial cuna / jardín / cuna-jardín
FIELDS = ["COD_MOD", "ANEXO", "CODLOCAL", "CEN_EDU", "NIV_MOD", "D_NIV_MOD", "D_FORMA", "GESTION", "GES_DEP",
          "D_ESTADO", "NLAT_IE", "NLONG_IE"]


def _newest_listed() -> str:
    try:
        r = requests.get(FOLDER, headers={"User-Agent": USER_AGENT}, timeout=60)
        r.raise_for_status()
        names = sorted(set(re.findall(r"Padron_web_\d{8}\.zip", r.text)))
        if names:
            return names[-1]
    except Exception as e:  # noqa: BLE001 - the folder page is only for discovery; fall back to the pinned file
        print(f"  ESCALE folder page unavailable ({e}); using {PINNED}")
    return PINNED


def _cached() -> list:
    return sorted(raw_dir(META).glob("Padron_web_*.zip"))


def fetch(refresh: bool) -> None:
    # Reuse the newest cached release unless asked to refresh; otherwise take the newest one the folder lists.
    name = _cached()[-1].name if _cached() and not refresh else _newest_listed()
    META["download_urls"] = [DOC_BASE + name]
    _fetch(DOC_BASE + name, raw_dir(META) / name, refresh=refresh, note="ESCALE Padrón de Servicios Educativos")


def _services_csv():
    """Padron_web.dbf (cp850) -> a UTF-8 CSV of the fields used here, in file order."""
    z_path = _cached()[-1]
    META["download_urls"] = [DOC_BASE + z_path.name]
    out_dir = raw_dir(META) / "extract"
    out_dir.mkdir(parents=True, exist_ok=True)
    dbf = out_dir / "Padron_web.dbf"
    with zipfile.ZipFile(z_path) as z:
        dbf.write_bytes(z.read("Padron_web.dbf"))
    meta, _, _, arrays = pyogrio.raw.read(dbf, read_geometry=False, encoding="cp850", columns=FIELDS)
    cols = dict(zip(meta["fields"].tolist(), arrays))
    out = out_dir / "padron_services.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        for i in range(len(cols["COD_MOD"])):
            row = []
            for c in FIELDS:
                v = cols[c][i]
                if isinstance(v, float):
                    v = "" if math.isnan(v) else repr(float(v))
                row.append("" if v is None else str(v).strip())
            w.writerow(row)
    dbf.unlink()
    return out, z_path.name


def build(log: DropLog) -> dict:
    src = META["source"]
    xw = load_crosswalk(src)
    path, zip_name = _services_csv()
    con = duckdb.connect()
    con.execute(f"""CREATE TABLE svc0 AS SELECT COD_MOD || '-' || ANEXO AS id, nullif(CODLOCAL, '') AS codlocal,
            CEN_EDU AS name, NIV_MOD AS niv, D_NIV_MOD AS d_niv, D_FORMA AS forma, D_ESTADO AS estado,
            'GESTION=' || coalesce(GESTION, '') || '|GES_DEP=' || coalesce(GES_DEP, '') AS raw,
            TRY_CAST(NLAT_IE AS DOUBLE) AS lat, TRY_CAST(NLONG_IE AS DOUBLE) AS lon
        FROM read_csv('{path}', header=true, all_varchar=true)""")
    n_in, n_ids = con.execute("SELECT count(*), count(DISTINCT id) FROM svc0").fetchone()
    assert n_in == n_ids, f"{src}: COD_MOD-ANEXO is not unique"

    core_in = ", ".join(f"'{k}'" for k in CORE)
    prio = " ".join(f"WHEN '{k}' THEN {i}" for i, k in enumerate(CORE))
    lvl = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in CORE.items() if v)
    con.execute(f"""CREATE TABLE svc AS SELECT *,
            CASE WHEN estado IS DISTINCT FROM 'Activo' THEN 'inactive'
                 WHEN forma IS DISTINCT FROM 'Escolarizada' THEN 'out'
                 WHEN niv IN ({core_in}) THEN 'core'
                 WHEN niv IN ({', '.join(f"'{k}'" for k in PRE)}) THEN 'pre'
                 ELSE 'out' END AS kind,
            CASE niv {prio} ELSE 99 END AS prio,
            CASE niv {lvl} ELSE NULL END AS lvl,
            CASE WHEN codlocal IS NOT NULL THEN 'loc:' || codlocal ELSE 'mod:' || id END AS site
        FROM svc0""")
    for i, e in con.execute("SELECT id, estado FROM svc WHERE kind = 'inactive' ORDER BY id").fetchall():
        log.add(src, i, "register_inactive", f"D_ESTADO={e}")
    for i, f, d in con.execute("SELECT id, forma, d_niv FROM svc WHERE kind = 'out' ORDER BY id").fetchall():
        log.add(src, i, "register_out_of_scope", d if f == "Escolarizada" else f"D_FORMA={f}|{d}")

    con.execute("CREATE TABLE kept_sites AS SELECT DISTINCT site FROM svc WHERE kind = 'core'")
    for i, d in con.execute("""SELECT id, d_niv FROM svc WHERE kind = 'pre'
            AND site NOT IN (SELECT site FROM kept_sites) ORDER BY id""").fetchall():
        log.add(src, i, "register_out_of_scope", f"{d} (inicial-only local)")

    con.execute("CREATE TABLE mem0 AS SELECT * FROM svc WHERE kind IN ('core', 'pre') AND site IN (SELECT site FROM kept_sites)")
    # Management of a site: the most common value among its services (ties: lowest value).
    con.execute("""CREATE TABLE site_mgmt AS SELECT site, raw FROM (
            SELECT site, raw, count(*) AS n, row_number() OVER (PARTITION BY site ORDER BY count(*) DESC, raw) AS rk
            FROM mem0 GROUP BY site, raw) WHERE rk = 1""")
    for site, detail in con.execute("""SELECT site, string_agg(raw || ':' || n, '; ' ORDER BY n DESC, raw) FROM (
            SELECT site, raw, count(*) AS n FROM mem0 GROUP BY ALL)
            GROUP BY site HAVING count(*) > 1 ORDER BY site""").fetchall():
        log.add(src, site, "register_site_mixed_management_flag", f"kept the most common; {detail}")

    con.execute("""CREATE TABLE members AS SELECT m.*,
            row_number() OVER (PARTITION BY m.site ORDER BY (m.raw <> s.raw), (m.kind <> 'core'), m.prio, m.id) AS rk_main,
            row_number() OVER (PARTITION BY m.site ORDER BY (m.lat IS NULL OR m.lon IS NULL OR (m.lat = 0 AND m.lon = 0)),
                               (m.raw <> s.raw), (m.kind <> 'core'), m.prio, m.id) AS rk_xy
        FROM mem0 m JOIN site_mgmt s USING (site)""")
    for i, site in con.execute("SELECT id, site FROM members WHERE rk_main > 1 ORDER BY id").fetchall():
        log.add(src, i, "register_collapsed_to_site", site)

    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    con.execute(f"""CREATE TABLE pts AS
        WITH lv AS (SELECT site, count(DISTINCT lvl) AS n_lvl, min(lvl) AS one_lvl FROM members GROUP BY site)
        SELECT '{src}' AS source, m.site AS source_id, '{META["country_iso3"]}' AS country_iso3, xy.lat, xy.lon,
               CASE WHEN lv.n_lvl > 1 THEN 'multiple' WHEN lv.n_lvl = 1 THEN lv.one_lvl ELSE 'unknown' END AS level,
               m.raw AS mgmt_type_raw, coalesce(x.mgmt_type, 'unknown') AS mgmt_type,
               {META["reference_year"]}::INTEGER AS year, m.name, coalesce(x.grp, 'unknown') AS "group"
        FROM members m
        JOIN members xy ON xy.site = m.site AND xy.rk_xy = 1
        JOIN lv ON lv.site = m.site
        LEFT JOIN xw x ON x.value = m.raw
        WHERE m.rk_main = 1
        ORDER BY m.site""")
    for raw, n in con.execute("""SELECT mgmt_type_raw, count(*) FROM pts
            WHERE mgmt_type_raw NOT IN (SELECT value FROM xw) GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, raw, "register_unmapped_management_value_flag", f"{n} sites")
    stats = write_points(con, "pts", META, log)
    stats["file"] = zip_name
    stats["n_service_rows"] = n_in
    stats["by_level"] = dict(con.execute("SELECT level, count(*) FROM _ok GROUP BY 1 ORDER BY 2 DESC").fetchall())
    con.close()
    return stats
