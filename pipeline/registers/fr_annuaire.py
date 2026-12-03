"""France: Annuaire de l'éducation (data.education.gouv.fr, fr-en-annuaire-education).

Covers open public and private educational establishments in Metropolitan France and the five overseas departments
(DROM: Guadeloupe, Martinique, Guyane, La Réunion, Mayotte), which belong to ISO-3 FRA in Natural Earth. The overseas
collectivities (region 00: Saint-Pierre-et-Miquelon, Saint-Barthélemy, Saint-Martin, Wallis-et-Futuna, Polynésie
française, Nouvelle-Calédonie) have separate ISO-3 codes in Natural Earth and are dropped as register_out_of_scope.

Scope. Kept: Ecole (excluding pre-primary-only maternelles where ecole_maternelle=1 and ecole_elementaire=0), Collège,
Lycée, EREA (adapted regional secondary schools), Médicosocial (IME/ITEP/IEM/IES special-education establishments),
and Autre (370 Maisons Familiales Rurales and 4 collèges expérimentaux). Dropped: Service Administratif, Information
et orientation, and rows with null type_etablissement (post-secondary-only STS/CPGE schools and CIOs).
Level: Ecole -> primary; Collège, Lycée, EREA, Autre -> secondary; Médico-social -> unknown.
Management: statut_public_prive + '|' + type_contrat_prive through pipeline/crosswalks/fr_annuaire.csv.
"""
from __future__ import annotations

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

SNAPSHOT = "2026-12-03"
URL = "https://data.education.gouv.fr/api/explore/v2.1/catalog/datasets/fr-en-annuaire-education/exports/csv?delimiter=%3B"
CSV = f"fr-en-annuaire-education_{SNAPSHOT}.csv"

META = {
    "source": "fr_annuaire",
    "country_iso3": "FRA",
    "name": f"Annuaire de l'éducation (snapshot {SNAPSHOT})",
    "publisher": "Direction du numérique pour l'éducation (DNE), Ministère de l'Éducation nationale",
    "url": "https://data.education.gouv.fr/explore/dataset/fr-en-annuaire-education/",
    "download_urls": [URL],
    "licence": "Licence Ouverte v2.0 (Etalab)",
    "licence_url": "https://www.etalab.gouv.fr/wp-content/uploads/2017/04/ETALAB-Licence-Ouverte-v2.0.pdf",
    "reference_year": int(SNAPSHOT[:4]),
    "notes": ("Open primary, secondary, vocational (incl. MFR and EREA) and médico-social special-education "
              "establishments in Metropolitan France and the five DROMs. Pre-primary-only maternelles, post-secondary-"
              "only STS/CPGE units, administrative/CIO offices and overseas collectivities (COMs, separate ISO-3 "
              "codes) are dropped. Splits privé sous contrat (private_government_dependent) from hors contrat "
              "(private_independent); religious affiliation is not recorded."),
}

# Rough bounding boxes for Metropolitan France + Corsica and the five DROMs (lon_min, lon_max, lat_min, lat_max).
BBOXES = {
    "metro": (-5.5, 9.8, 41.2, 51.2),
    "01": (-61.9, -60.9, 15.8, 16.6),   # Guadeloupe
    "02": (-61.3, -60.7, 14.3, 15.0),   # Martinique
    "03": (-54.7, -51.5, 2.0, 5.9),     # Guyane
    "04": (55.1, 55.9, -21.5, -20.8),   # La Réunion
    "06": (44.9, 45.4, -13.1, -12.6),   # Mayotte
}
KEEP_TYPES = {"Ecole", "Collège", "Lycée", "EREA", "Médico-social", "Autre"}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / CSV, refresh=refresh,
                 note=f"Annuaire de l'éducation full CSV export (snapshot {SNAPSHOT})")


def build(log: DropLog) -> dict:
    src = META["source"]
    path = raw_dir(META) / CSV
    con = duckdb.connect()
    con.execute(f"""CREATE TABLE raw AS SELECT * FROM read_csv('{path}', delim=';', header=true, all_varchar=true,
        encoding='utf-8', strict_mode=true)""")
    cols = {r[0] for r in con.execute("DESCRIBE raw").fetchall()}
    need = {"identifiant_de_l_etablissement", "nom_etablissement", "type_etablissement", "statut_public_prive",
            "type_contrat_prive", "ecole_maternelle", "ecole_elementaire", "etat", "code_region", "libelle_nature",
            "latitude", "longitude"}
    assert need <= cols, f"{src}: missing columns {sorted(need - cols)}"

    con.execute("""CREATE TABLE r0 AS SELECT
            trim(identifiant_de_l_etablissement) AS sid,
            trim(nom_etablissement) AS name,
            trim(type_etablissement) AS typ,
            trim(libelle_nature) AS nature,
            trim(etat) AS etat,
            trim(code_region) AS reg_code,
            trim(ecole_maternelle) AS mat,
            trim(ecole_elementaire) AS elem,
            coalesce(nullif(trim(statut_public_prive), ''), '(missing)') || '|' ||
                coalesce(nullif(trim(type_contrat_prive), ''), '(missing)') AS mgmt_raw,
            try_cast(latitude AS DOUBLE) AS lat,
            try_cast(longitude AS DOUBLE) AS lon
        FROM raw""")

    # Inactive records (the Annuaire publishes only OUVERT, check defensively).
    for sid, st in con.execute("SELECT sid, etat FROM r0 WHERE etat IS DISTINCT FROM 'OUVERT' ORDER BY sid").fetchall():
        log.add(src, sid, "register_inactive", f"etat={st}")
    con.execute("CREATE TABLE r1 AS SELECT * FROM r0 WHERE etat = 'OUVERT'")

    # Scope: drop COMs (region 00, separate ISO-3 codes in Natural Earth), non-school types, and maternelle-only.
    keep_sql = ", ".join(f"'{t}'" for t in sorted(KEEP_TYPES))
    con.execute(f"""CREATE TABLE classified AS SELECT *,
            CASE
                WHEN reg_code = '00' THEN 'out_com'
                WHEN typ IS NULL OR typ NOT IN ({keep_sql}) THEN 'out_type'
                WHEN typ = 'Ecole' AND mat = '1' AND coalesce(elem, '0') = '0' THEN 'out_mat'
                ELSE 'keep'
            END AS scope
        FROM r1""")
    for sid, scope, typ, nat in con.execute("""SELECT sid, scope, coalesce(typ, 'NULL'), coalesce(nature, '')
            FROM classified WHERE scope <> 'keep' ORDER BY sid""").fetchall():
        detail = ("overseas collectivity (region 00; separate ISO-3)" if scope == "out_com"
                  else "maternelle only (pre-primary)" if scope == "out_mat"
                  else f"{typ}: {nat}")
        log.add(src, sid, "register_out_of_scope", detail)
    con.execute("CREATE TABLE s AS SELECT * FROM classified WHERE scope = 'keep'")

    # Rough bounding-box check by territory (Metropolitan France + five DROMs).
    con.execute("CREATE TABLE bbox (k VARCHAR, lon0 DOUBLE, lon1 DOUBLE, lat0 DOUBLE, lat1 DOUBLE)")
    con.executemany("INSERT INTO bbox VALUES (?, ?, ?, ?, ?)", [(k, *v) for k, v in sorted(BBOXES.items())])
    outside = """s.lat IS NOT NULL AND s.lon IS NOT NULL AND NOT (abs(s.lat) < 1e-6 AND abs(s.lon) < 1e-6)
        AND NOT (s.lon BETWEEN b.lon0 AND b.lon1 AND s.lat BETWEEN b.lat0 AND b.lat1)"""
    for sid, lat, lon, rc in con.execute(f"""SELECT s.sid, s.lat, s.lon, s.reg_code
            FROM s JOIN bbox b ON b.k = CASE WHEN s.reg_code IN ('01','02','03','04','06') THEN s.reg_code ELSE 'metro' END
            WHERE {outside} ORDER BY s.sid""").fetchall():
        log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon} (region {rc})")
    con.execute(f"""CREATE OR REPLACE TABLE s AS SELECT s.*
        FROM s JOIN bbox b ON b.k = CASE WHEN s.reg_code IN ('01','02','03','04','06') THEN s.reg_code ELSE 'metro' END
        WHERE NOT ({outside})""")

    xw = load_crosswalk(src)
    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    for val, n in con.execute("""SELECT mgmt_raw, count(*) FROM s WHERE mgmt_raw NOT IN (SELECT value FROM xw)
            GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, val, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")

    con.execute(f"""CREATE TABLE reg AS SELECT
            '{src}' AS source, s.sid AS source_id, '{META['country_iso3']}' AS country_iso3,
            s.lat, s.lon,
            CASE WHEN s.typ = 'Ecole' THEN 'primary'
                 WHEN s.typ IN ('Collège', 'Lycée', 'EREA', 'Autre') THEN 'secondary'
                 ELSE 'unknown' END AS level,
            s.mgmt_raw AS mgmt_type_raw, coalesce(xw.mgmt_type, 'unknown') AS mgmt_type,
            {META['reference_year']}::INTEGER AS year, nullif(s.name, '') AS name,
            coalesce(xw.grp, 'unknown') AS "group"
        FROM s LEFT JOIN xw ON s.mgmt_raw = xw.value
        ORDER BY source_id""")
    stats = write_points(con, "reg", META, log)
    con.close()
    return stats
