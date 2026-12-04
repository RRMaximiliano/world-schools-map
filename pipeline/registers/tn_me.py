"""Tunisia Ministry of Education public school directory with GPS."""
import csv

import common
from registers import raw_dir
from registers._point_rows import build_points

URL = (
    "https://catalog.data.gov.tn/dataset/d400669d-34b4-4428-ac62-88488f7a69dc/resource/"
    "cf33062e-aeec-473e-8409-5b0bd87d37a6/download/liste-des-etablissements-scolaires-publics.csv"
)
CA = "http://crt.sectigo.com/SectigoPublicServerAuthenticationCADVR36.crt"
META = {
    "source": "tn_me",
    "country_iso3": "TUN",
    "public_only": True,   # lists public schools only, or mostly (see DECISIONS.md)
    "name": "Les établissements scolaires publics",
    "publisher": "Ministère de l’Éducation, Tunisie",
    "url": "https://catalog.data.gov.tn/fr/dataset/etablissement-scolaire-public",
    "download_urls": [URL],
    "licence": "ODbL 1.0",
    "licence_url": "https://opendatacommons.org/licenses/odbl/1-0/",
    "reference_year": 2026,
    "coverage": "public schools only",
    "notes": ("The March 2026 public directory identifies primary and secondary schools with coordinates. "
              "The separate private directory supplies addresses without GPS."),
}
BBOX = (7.4, 11.7, 30.1, 37.7)
LEVEL = {"ابتدائي": "primary", "ثانوي": "secondary"}
FILE = "public-2026.csv"


def fetch(refresh):
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, extra_ca=CA, note=META["name"])


def build(log):
    def rows():
        seen = set()
        with (raw_dir(META) / FILE).open(encoding="utf-8-sig", newline="") as file:
            for index, row in enumerate(csv.DictReader(file, delimiter=";"), 2):
                sid = f"public:{index}"
                level = row["نوع المؤسسة"].strip()
                if level not in LEVEL:
                    log.add(META["source"], sid, "register_out_of_scope", level)
                    continue
                name = " ".join(row["إسم المؤسّسة"].split())
                lat, lon = row["خط العرض"], row["خط الطول"]
                key = (row["المندوبية الجهوية للتربية"], row["المعتمدية"], name, level, lat, lon)
                if key in seen:
                    log.add(META["source"], sid, "register_collapsed_to_site", name)
                    continue
                seen.add(key)
                yield sid, name, LEVEL[level], "public directory", lat, lon

    return build_points(rows(), META, BBOX, log)
