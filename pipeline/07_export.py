"""Downloadable school lists: one zip per country and one for the world, plus a Parquet file of every school.

Every row names where the school's location and its public or private status came from, and under which terms.
Each zip holds the schools CSV, sources.csv (one row per source used in the file, with its licence) and README.txt.

Input   data/processed/schools.parquet, data/processed/stats_registers.json
Output  data/export/schools_<ISO3>.zip, data/export/schools_world.zip, data/export/schools_world.parquet
        (not in git: uploaded as assets of the GitHub Release "data-latest")
        site/data/downloads.json (file names, sizes and row counts, read by the country card)
"""
from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path

import duckdb

from common import PROCESSED, ROOT, SITE_DATA, read_json, write_json

EXPORT = ROOT / "data" / "export"
RELEASE_URL = "https://github.com/RRMaximiliano/world-schools-map/releases/download/data-latest/"
ZIP_TIME = (2026, 1, 1, 0, 0, 0)   # fixed timestamp inside the zips, so an unchanged build gives identical files
OSM = {"source": "osm", "name": "OpenStreetMap (amenity=school), via QLever", "publisher": "OpenStreetMap contributors",
       "url": "https://www.openstreetmap.org/", "licence": "ODbL 1.0", "licence_url": "https://opendatacommons.org/licenses/odbl/1-0/",
       "reference_year": "", "coverage": ""}

COLUMNS = """
  school_id       source and record ID joined by a colon; unique in the file
  name            school name as published by the source (may be empty)
  country_iso3    ISO 3166-1 alpha-3 code of the country or territory the school is mapped in; empty for the few
                  schools outside every country outline (small islands), which are in the world file only
  lat, lon        WGS84 coordinates, rounded to 6 decimals
  level           primary, secondary, pre_primary, multiple or unknown
  management      public, non_state or unknown
  mgmt_type       UIS/OECD detail: public, private_government_dependent, private_independent, private_unspecified, unknown
  operator_group  for non-state schools: private, religious, community or ngo_nonprofit; for public schools: public,
                  or public_inferred where the project reads a register category as public that the register does not
                  call government (Sudan's "normal"; see DECISIONS.md);
                  otherwise untagged, unknown or unmapped
  mgmt_type_raw   the source's own value behind the classification, as published
  type_source     where the public or private status comes from: a register's source code, osm, or empty if unknown
  record_source   where the school's location and record come from: a register's source code or osm
  record_id       the record's ID in that source (for OpenStreetMap, node/…, way/… or relation/…)
  record_url      link to the OpenStreetMap object, where the record comes from OpenStreetMap
  reference_year  the register's reference year, if it has one
  osm_only        true for an OpenStreetMap school in a country with a full official register that matched no register
                  school; such schools may be closed, duplicated or not schools at all
  licence         the terms of record_source (see sources.csv)
  location_precision  exact for source-supplied coordinates, or admin_area for a generated point inside the
                      reported administrative area when the register gives no coordinates
"""


def readme(scope: str, n: int, version: str) -> str:
    return f"""World schools map: school list for {scope}
Build {version}. {n:,} schools.
https://www.rrmaximiliano.com/world-schools-map/
https://github.com/RRMaximiliano/world-schools-map

Each row is one school on the map: a record from an official school register where the country has one, otherwise
an OpenStreetMap school. A match to a register with coordinates uses the register record. For registers without
coordinates a name match keeps the OpenStreetMap coordinates. How the matching and the public or private
classification work is in the repository's README.md and DECISIONS.md.

Columns
{COLUMNS}
Licences
Rows from OpenStreetMap are (c) OpenStreetMap contributors under the Open Database Licence 1.0. Because this file
combines them with register records, the file as a whole is a derivative database under the ODbL: if you publish a
database built from it, share it under the ODbL and credit OpenStreetMap contributors. Register rows also keep their
publishers' terms, listed in sources.csv with each publisher's name and link. "Not stated" means the publisher gives
no licence; check with the publisher before reusing those rows beyond research.

Caveats
Coverage differs a lot between countries; see "Coverage by country" on the map. Some registers list public schools
only (sources.csv, column public_only), so non-state shares computed from those countries are too low. A share of schools
is not a share of students.
"""


def main() -> None:
    EXPORT.mkdir(parents=True, exist_ok=True)
    stats = read_json(PROCESSED / "stats_registers.json")
    version = max(v.get("retrieved", "") for v in stats["sources"].values())
    metas = {OSM["source"]: OSM}
    for src, v in stats["sources"].items():
        m = v["meta"]
        metas[src] = {k: m.get(k) or "" for k in ("source", "name", "publisher", "url", "licence", "licence_url",
                                                  "reference_year", "coverage")}
        kinds = {"type_only": "type only (no coordinates)", "approximate": "approximate (administrative area)"}
        metas[src]["kind"] = kinds.get(m.get("kind"), "points")
        metas[src]["public_only"] = "true" if m.get("public_only") else ""
        metas[src].update({f"boundary_{k}": v for k, v in m.get("boundaries", {}).items()})
    OSM.update(kind="points", public_only="")

    con = duckdb.connect()
    con.execute("SET threads TO 4")
    con.execute("CREATE TABLE lic (source VARCHAR, licence VARCHAR)")
    con.executemany("INSERT INTO lic VALUES (?, ?)", [(k, m["licence"] or "Not stated") for k, m in metas.items()])
    # A coordinate-free register's type provenance follows an OSM tag if present, or starts the field otherwise.
    # For a point register, "| type from OSM operator:type=" marks a type taken from OpenStreetMap.
    con.execute(f"""CREATE TABLE x AS SELECT
          s.source || ':' || s.source_id AS school_id, coalesce(s.name, '') AS name, s.country_iso3,
          round(s.lat, 6) AS lat, round(s.lon, 6) AS lon, coalesce(s.level, 'unknown') AS level,
          CASE WHEN s.mgmt_type = 'public' THEN 'public' WHEN s.mgmt_type LIKE 'private%' THEN 'non_state' ELSE 'unknown' END AS management,
          s.mgmt_type, coalesce(s.osm_group, 'unknown') AS operator_group, trim(coalesce(s.mgmt_type_raw, ''), ' |') AS mgmt_type_raw,
          CASE WHEN s.mgmt_type = 'unknown' THEN ''
               WHEN s.source <> 'osm' AND s.mgmt_type_raw LIKE '%| type from OSM operator:type=%' THEN 'osm'
               WHEN s.source = 'osm' THEN coalesce(
                    nullif(regexp_extract(s.mgmt_type_raw, '(?:^|\\| )type from ([a-z0-9_]+):', 1), ''), 'osm')
               ELSE s.source END AS type_source,
          s.source AS record_source, s.source_id AS record_id,
          CASE WHEN s.source = 'osm' THEN 'https://www.openstreetmap.org/' || s.source_id ELSE '' END AS record_url,
          s.year AS reference_year, coalesce(s.osm_only, false) AS osm_only, lic.licence,
          CASE WHEN s.loc_approx THEN 'admin_area' ELSE 'exact' END AS location_precision
        FROM '{PROCESSED / 'schools.parquet'}' s JOIN lic USING (source)
        ORDER BY s.country_iso3, s.source, s.source_id""")
    n_all = con.execute("SELECT count(*) FROM x").fetchone()[0]
    n_src = con.execute(f"SELECT count(*) FROM '{PROCESSED / 'schools.parquet'}'").fetchone()[0]
    assert n_all == n_src, f"export rows {n_all} differ from schools.parquet {n_src} (a source has no licence entry?)"
    cols = [c[0] for c in con.execute("DESCRIBE x").fetchall()]

    def write_zip(path: Path, where: str, params: list, scope: str, stem: str) -> int:
        rows = con.execute(f"SELECT * FROM x WHERE {where} ORDER BY country_iso3, record_source, record_id", params).fetchall()
        used = sorted({r[cols.index("record_source")] for r in rows} | {r[cols.index("type_source")] for r in rows} - {""})
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            w.writerow(["true" if v is True else "false" if v is False else "" if v is None else v for v in r])
        sbuf = io.StringIO()
        sw = csv.writer(sbuf, lineterminator="\n")
        skeys = ["source", "name", "publisher", "url", "licence", "licence_url", "reference_year", "coverage", "kind", "public_only",
                 "boundary_name", "boundary_publisher", "boundary_url", "boundary_licence", "boundary_licence_url"]
        sw.writerow(skeys)
        for s in used:
            sw.writerow([metas[s].get(k, "") for k in skeys])
        tmp = path.with_suffix(".tmp")
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for name, text in ((f"{stem}.csv", buf.getvalue()), ("sources.csv", sbuf.getvalue()),
                               ("README.txt", readme(scope, len(rows), version))):
                info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                z.writestr(info, text.encode("utf-8"))
        tmp.replace(path)
        return len(rows)

    out = {"version": version, "base_url": RELEASE_URL, "n_schools": n_all, "countries": {}}
    isos = [r[0] for r in con.execute("SELECT DISTINCT country_iso3 FROM x WHERE country_iso3 IS NOT NULL ORDER BY 1").fetchall()]
    for iso in isos:
        f = EXPORT / f"schools_{iso}.zip"
        n = write_zip(f, "country_iso3 = ?", [iso], iso, f"schools_{iso}")
        out["countries"][iso] = {"file": f.name, "bytes": f.stat().st_size, "n": n}
    # Schools outside every country outline (mostly OpenStreetMap schools on small islands that Natural Earth's
    # 1:10m outlines leave out) have no country, so they are only in the world files.
    out["n_no_country"] = con.execute("SELECT count(*) FROM x WHERE country_iso3 IS NULL").fetchone()[0]
    total = sum(c["n"] for c in out["countries"].values())
    assert total + out["n_no_country"] == n_all, f"country files hold {total} rows, expected {n_all - out['n_no_country']}"
    f = EXPORT / "schools_world.zip"
    write_zip(f, "true", [], "the world", "schools_world")
    out["world_zip"] = {"file": f.name, "bytes": f.stat().st_size, "n": n_all}
    f = EXPORT / "schools_world.parquet"
    con.execute("SET threads TO 1")
    con.execute(f"""COPY (SELECT * FROM x ORDER BY country_iso3, record_source, record_id)
        TO '{f}' (FORMAT parquet, COMPRESSION zstd)""")
    out["world_parquet"] = {"file": f.name, "bytes": f.stat().st_size, "n": n_all}
    stale = {p.name for p in EXPORT.glob("schools_*.zip")} - {c["file"] for c in out["countries"].values()} - {"schools_world.zip"}
    for name in sorted(stale):
        (EXPORT / name).unlink()
    write_json(out, SITE_DATA / "downloads.json", indent=None)
    print(f"{len(isos)} country files, {n_all:,} schools; world zip {out['world_zip']['bytes'] / 1e6:.0f} MB, "
          f"parquet {out['world_parquet']['bytes'] / 1e6:.0f} MB; removed {len(stale)} stale files")


if __name__ == "__main__":
    main()
