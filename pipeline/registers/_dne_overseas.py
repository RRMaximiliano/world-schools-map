"""Filtered Annuaire de l'éducation exports for separately mapped French collectivities."""
import csv
from urllib.parse import urlencode

import common
from registers import raw_dir
from registers._point_rows import build_points
from registers.fr_annuaire import KEEP_TYPES

SNAPSHOT = "2026-12-04"
CATALOGUE = "https://data.education.gouv.fr/explore/dataset/fr-en-annuaire-education/"
EXPORT = ("https://data.education.gouv.fr/api/explore/v2.1/catalog/datasets/"
          "fr-en-annuaire-education/exports/csv")
FILENAME = f"annuaire-{SNAPSHOT}.csv"


def metadata(source, iso3, territory, department, notes):
    query = urlencode({"where": f"code_departement = '{department}'", "delimiter": ";"})
    return {
        "source": source,
        "country_iso3": iso3,
        "name": f"Annuaire de l'éducation — {territory}",
        "publisher": "Direction du numérique pour l'éducation (DNE), Ministère de l'Éducation nationale",
        "url": CATALOGUE,
        "download_urls": [f"{EXPORT}?{query}"],
        "licence": "Licence Ouverte v2.0 (Etalab)",
        "licence_url": "https://www.etalab.gouv.fr/wp-content/uploads/2017/04/ETALAB-Licence-Ouverte-v2.0.pdf",
        "reference_year": int(SNAPSHOT[:4]),
        "notes": (f"Snapshot {SNAPSHOT}, department {department}. Open primary, secondary and special education. "
                  f"{notes} Points whose precision is given as Ville are approximate."),
    }


def fetch(meta, refresh):
    common.fetch(meta["download_urls"][0], raw_dir(meta) / FILENAME, refresh=refresh,
                 note=f"{meta['name']} ({SNAPSHOT})")


def build(meta, bbox, department, log, campus_duplicates=None, combined_sites=()):
    source = meta["source"]
    campus_duplicates = campus_duplicates or {}

    def rows():
        with (raw_dir(meta) / FILENAME).open(encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file, delimiter=";"):
                sid = row["identifiant_de_l_etablissement"].strip()
                name = row["nom_etablissement"].strip()
                typ = row["type_etablissement"]
                assert row["code_departement"] == department and sid, (source, department, sid)
                if row["etat"] != "OUVERT":
                    log.add(source, sid, "register_inactive", row["etat"])
                    continue
                if typ not in KEEP_TYPES or (
                    typ == "Ecole" and row["ecole_maternelle"] == "1" and row["ecole_elementaire"] != "1"
                ):
                    log.add(source, sid, "register_out_of_scope", row["libelle_nature"])
                    continue
                if row["type_rattachement_etablissement_mere"] == "FILIERE OU DEPARTEMENT OU SECTION":
                    log.add(source, sid, "register_collapsed_to_site", row["etablissement_mere"])
                    continue
                duplicate = campus_duplicates.get((sid, name), campus_duplicates.get(sid))
                if duplicate:
                    log.add(source, sid, "register_collapsed_to_site", f"{name} → {duplicate}")
                    continue
                if row["precision_localisation"] == "Ville":
                    log.add(source, sid, "register_approximate_coordinate_flag", name)
                if sid in combined_sites:
                    level = "multiple"
                elif typ == "Ecole":
                    level = "primary"
                elif typ == "Médico-social":
                    level = "unknown"
                else:
                    level = "secondary"
                status = row["statut_public_prive"].strip() or "(missing)"
                contract = row["type_contrat_prive"].strip() or "(missing)"
                yield sid, name, level, f"{status}|{contract}", row["latitude"], row["longitude"]

    return build_points(rows(), meta, bbox, log)
