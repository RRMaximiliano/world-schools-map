"""Belgium (Fédération Wallonie-Bruxelles): FASE school directory (ODWB, CC BY).

Covers primary, secondary, vocational (CEFA) and special-education school implantations in Wallonia and the
French-speaking network of Brussels-Capital. Partial coverage of Belgium: Flanders publishes a POI WFS
(`geo.api.vlaanderen.be/POI/wfs`) with coordinates but no `onderwijsnet` (public/free network) attribute, and its
institutional API (`onderwijs.api.vlaanderen.be`) requires portal registration; the German-speaking Community
publishes no open geocoded directory.

Scope. Kept `type_d_enseignement`: Primaire ordinaire, Primaire spécialisé, Secondaire ordinaire, Secondaire
spécialisé, Secondaire CEFA. Dropped (`register_out_of_scope`): Maternel ordinaire/spécialisé (pre-primary),
Artistique à horaire réduit (part-time arts academies), adult education (Enseignement secondaire/supérieur pour
Adultes, Enseignement pour Adultes en alternance), and higher education (Haute École, École supérieure des Arts,
Université). Rows sharing the same `ndeg_fase_de_l_implantation` (e.g. primary + secondary at one site) are
collapsed to one site (`register_collapsed_to_site`).
"""
from __future__ import annotations

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

SNAPSHOT = "2026-12-03"
URL = ("https://www.odwb.be/api/explore/v2.1/catalog/datasets/"
       "fwb-age-fichier-signaletique-des-etablissements-d-enseignement-de-la-federation-/exports/csv?delimiter=%3B")
CSV = f"fwb_fase_{SNAPSHOT}.csv"

META = {
    "source": "be_fwb",
    "country_iso3": "BEL",
    "name": "FASE — Fichier signalétique des établissements d'enseignement de la Fédération Wallonie-Bruxelles",
    "publisher": "Administration générale de l'Enseignement (AGE), Fédération Wallonie-Bruxelles (via ODWB)",
    "url": "https://www.odwb.be/explore/dataset/fwb-age-fichier-signaletique-des-etablissements-d-enseignement-de-la-federation-/information/",
    "download_urls": [URL],
    "licence": "CC BY 4.0 (ODWB / Fédération Wallonie-Bruxelles)",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2026,
    "coverage": "Fédération Wallonie-Bruxelles (Wallonia and French-speaking Brussels)",
    "notes": ("Partial coverage of Belgium: covers all subsidised and Community primary, secondary, CEFA and special "
              "school sites (implantations) of the Fédération Wallonie-Bruxelles. Flanders' open POI WFS has "
              "coordinates but lacks an onderwijsnet (public/free) field, and its institutional API requires "
              "registration; the German-speaking Community has no open geocoded file. Subsidised free schools "
              "(Libre confessionnel / non confessionnel) are mapped to private_government_dependent."),
}

BBOX = (2.5, 6.5, 49.4, 51.6)   # Belgium (lon_min, lon_max, lat_min, lat_max)
PRIMARY_TYPES = {"Primaire ordinaire", "Primaire spécialisé"}
SECONDARY_TYPES = {"Secondaire ordinaire", "Secondaire spécialisé", "Secondaire CEFA"}
KEEP_TYPES = PRIMARY_TYPES | SECONDARY_TYPES


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / CSV, refresh=refresh,
                 note=f"ODWB FASE directory of Fédération Wallonie-Bruxelles schools ({SNAPSHOT})")


def build(log: DropLog) -> dict:
    src = META["source"]
    path = raw_dir(META) / CSV
    con = duckdb.connect()
    con.execute(f"""CREATE TABLE raw AS SELECT * FROM read_csv('{path}', delim=';', header=true, all_varchar=true,
        encoding='utf-8', strict_mode=true)""")

    keep_sql = ", ".join(f"'{t}'" for t in sorted(KEEP_TYPES))
    con.execute(f"""CREATE TABLE r0 AS SELECT
            regexp_replace(trim(ndeg_fase_de_l_implantation), '\\.0$', '') AS imp,
            regexp_replace(trim(ndeg_fase_de_l_etablissement), '\\.0$', '') AS etab,
            trim(nom_d_etablissement) AS name,
            trim(type_d_enseignement) AS typ,
            trim(reseau) AS reseau,
            try_cast(latitude AS DOUBLE) AS lat,
            try_cast(longitude AS DOUBLE) AS lon
        FROM raw""")

    for imp, etab, typ in con.execute(f"""SELECT coalesce(imp, etab, '?'), coalesce(etab, '?'), coalesce(typ, 'NULL')
            FROM r0 WHERE typ IS NULL OR typ NOT IN ({keep_sql}) ORDER BY 1, 2, 3""").fetchall():
        log.add(src, f"{imp}:{etab}", "register_out_of_scope", typ)

    # Collapse multiple services/levels at the same implantation site.
    con.execute(f"CREATE TABLE k AS SELECT * FROM r0 WHERE typ IN ({keep_sql}) AND imp IS NOT NULL AND imp <> ''")
    for imp, n, typs in con.execute("""SELECT imp, count(*), string_agg(typ, '+' ORDER BY typ)
            FROM k GROUP BY 1 HAVING count(*) > 1 ORDER BY 1""").fetchall():
        log.add(src, imp, "register_collapsed_to_site", f"{n} rows collapsed ({typs})")

    prim_sql = ", ".join(f"'{t}'" for t in sorted(PRIMARY_TYPES))
    sec_sql = ", ".join(f"'{t}'" for t in sorted(SECONDARY_TYPES))
    con.execute(f"""CREATE TABLE s AS SELECT
            imp AS sid,
            first(name ORDER BY typ, etab) AS name,
            first(reseau ORDER BY reseau, etab) AS mgmt_raw,
            CASE
                WHEN bool_or(typ IN ({prim_sql})) AND bool_or(typ IN ({sec_sql})) THEN 'multiple'
                WHEN bool_or(typ IN ({prim_sql})) THEN 'primary'
                WHEN bool_or(typ IN ({sec_sql})) THEN 'secondary'
                ELSE 'unknown'
            END AS level,
            first(lat ORDER BY lat NULLS LAST, etab) AS lat,
            first(lon ORDER BY lon NULLS LAST, etab) AS lon
        FROM k GROUP BY imp""")

    lon0, lon1, lat0, lat1 = BBOX
    outside = f"""lat IS NOT NULL AND lon IS NOT NULL AND NOT (abs(lat) < 1e-6 AND abs(lon) < 1e-6)
        AND NOT (lon BETWEEN {lon0} AND {lon1} AND lat BETWEEN {lat0} AND {lat1})"""
    for sid, lat, lon in con.execute(f"SELECT sid, lat, lon FROM s WHERE {outside} ORDER BY sid").fetchall():
        log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
    con.execute(f"CREATE OR REPLACE TABLE s AS SELECT * FROM s WHERE NOT ({outside})")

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
