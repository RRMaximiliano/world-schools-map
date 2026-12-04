"""Open copies of AEFE's points for currently accredited schools in a map unit."""
import csv

import common
from registers import raw_dir
from registers._point_rows import build_points

CATALOGUE = ("https://www.data.gouv.fr/datasets/"
             "geolocalisation-des-etablissements-du-reseau-denseignement-de-laefe")
ACCREDITATION = "https://www.legifrance.gouv.fr/loda/id/LEGITEXT000054352307"
URL = ("https://static.data.gouv.fr/resources/liste-des-etablissements-francais-a-letranger/"
       "20261021-145711/fr-en-geolocalisation-efe.csv")
FILE = "aefe-geolocalisation-2026-10-21.csv"


def metadata(source, iso3, country, notes):
    return {
        "source": source,
        "country_iso3": iso3,
        "name": f"AEFE geolocation directory — {country}",
        "publisher": "Agence pour l’enseignement français à l’étranger (AEFE), copy by Sébastien Ferry",
        "url": CATALOGUE,
        "download_urls": [URL],
        "licence": "Licence Ouverte v2.0 (Etalab)",
        "licence_url": "https://www.etalab.gouv.fr/wp-content/uploads/2017/04/ETALAB-Licence-Ouverte-v2.0.pdf",
        "reference_year": 2026,
        "coverage": "Schools in the AEFE network with verified levels and usable coordinates",
        "notes": (f"Coordinates from the openly licensed October 2026 copy of AEFE's map, which may include older "
                  f"positions. UAI codes and accredited levels checked against the June 2026 decree: {ACCREDITATION}. "
                  f"{notes}"),
    }


def fetch(meta, refresh):
    common.fetch(URL, raw_dir(meta) / FILE, refresh=refresh, tries=1, timeout=60, note=meta["name"])


def build(meta, country, bbox, schools, log, omissions=None):
    """schools maps the export's name to a verified UAI, level and management label."""
    omissions = omissions or {}

    def rows():
        with (raw_dir(meta) / FILE).open(encoding="utf-8-sig", newline="") as file:
            seen = set()
            for item in csv.DictReader(file, delimiter=";"):
                if item["pays"] != country:
                    continue
                name = item["nom"]
                if name not in schools:
                    reason, detail = omissions.get(name, ("register_unverified_current_school", item["ville"]))
                    log.add(meta["source"], name, reason, detail)
                    continue
                sid, level, management = schools[name]
                seen.add(name)
                yield sid, name, level, management, item["latitude"], item["longitude"]
            assert seen == schools.keys(), f"{meta['source']}: school missing from export: {schools.keys() - seen}"

    return build_points(rows(), meta, bbox, log)
