"""The Gambia: MoBSE's 2025 school directory, type-only by district."""
import json
from functools import lru_cache
from urllib.parse import urlencode
from zipfile import ZipFile

import openpyxl

import common
from registers import raw_dir
from registers._municipal import build_types, codes_at, polygon_index, words

WORKBOOK_URL = "https://www.mobse-website.org/documents/school-list.xlsx?" + urlencode({
    "download": 1,
    "sha256": "15b5faad6b4392739bfd331d8ecd6cf94ae37bc2b58b105749e77c589184c9aa",
    "version": "424a592cc0cabdc6b5c8f47960ae2c53cee04375585e4838d58e7624daac9927",
})
BOUNDARIES_URL = ("https://data.humdata.org/dataset/9f2ce756-2e50-4042-a952-32160977d223/resource/"
                  "7dec73e0-1c4f-403c-953e-cdad41c01b0e/download/gmb_admin_boundaries.geojson.zip")
WORKBOOK = "school-list-2025.xlsx"
BOUNDARIES = "gmb_admin_boundaries.geojson.zip"
META = {
    "source": "gm_mobse",
    "country_iso3": "GMB",
    "kind": "type_only",
    "name": "List of Schools 2025",
    "publisher": "Ministry of Basic and Secondary Education (MoBSE); boundaries OCHA COD-AB via HDX",
    "url": "https://www.mobse-website.org/publications/school-list",
    "download_urls": [WORKBOOK_URL, BOUNDARIES_URL],
    "licence": "Not stated; boundaries CC BY-IGO",
    "licence_url": None,
    "reference_year": 2025,
    "notes": ("Locally managed government, grant-aided and private basic and secondary schools. Matches by school "
              "name within OCHA COD districts; Banjul and Kanifing are grouped by council as in the register. "
              "The separate ECD directory is outside scope."),
}
LEVELS = {"LBS": "primary", "UBS": "secondary", "BCS": "multiple", "SSS": "secondary"}
GENERIC = {"school", "schools", "lower", "upper", "basic", "cycle", "senior", "primary",
           "secondary", "lbs", "ubs", "bcs", "sss"}
DISTRICT_NAMES = {
    "central badibou": "central baddibu",
    "foni berefet": "foni brefet",
    "foni bintang karanai": "foni bintang karenai",
    "jokadou": "jokadu",
    "kombo north": "kombo north st marie",
    "lower badibou": "lower baddibu",
    "upper badibou": "illiassa",
}
COUNCILS = {"GM01": "banjul", "GM05": "kanifing"}


def fetch(refresh):
    directory = raw_dir(META)
    common.fetch(WORKBOOK_URL, directory / WORKBOOK, refresh=refresh, timeout=60, tries=1, note=META["name"])
    common.fetch(BOUNDARIES_URL, directory / BOUNDARIES, refresh=refresh, timeout=60, tries=1,
                 note="OCHA COD-AB ADM2 district polygons")
    _boundaries.cache_clear()


@lru_cache(maxsize=1)
def _boundaries():
    with ZipFile(raw_dir(META) / BOUNDARIES) as zipped:
        features = json.loads(zipped.read("gmb_admin2.geojson"))["features"]
    names = {}
    for feature in features:
        props = feature["properties"]
        parent = props["adm1_pcode"]
        code = parent if parent in COUNCILS else props["adm2_pcode"]
        name = COUNCILS.get(parent, " ".join(words(props["adm2_name"])))
        assert name not in names or names[name] == code, f"Ambiguous boundary name: {name}"
        names[name] = code
        props["school_district"] = code
    tree, codes = polygon_index(features, "school_district")
    return tree, codes, names


def admin_codes(lat, lon):
    tree, codes, _ = _boundaries()
    return codes_at(tree, codes, lat, lon)


def normalize(name):
    return " ".join(word for word in words(name) if word not in GENERIC)


def build(log):
    _, _, names = _boundaries()

    def rows():
        book = openpyxl.load_workbook(raw_dir(META) / WORKBOOK, read_only=True, data_only=True)
        try:
            cells = book["Schs"].values
            next(cells)
            header = next(cells)
            fields = ("School code", "District", "School Name", "School Type", "Local Management")
            indices = [header.index(field) for field in fields]
            seen = set()
            for line, row in enumerate(cells, 3):
                sid, district, name, typ, management = (str(row[i] or "").strip() for i in indices)
                assert sid and sid not in seen, f"Missing or repeated school code in workbook row {line}: {sid}"
                seen.add(sid)
                if typ not in LEVELS:
                    log.add(META["source"], sid, "register_out_of_scope", typ)
                    continue
                key = " ".join(words(district))
                code = names.get(DISTRICT_NAMES.get(key, key))
                if code is None:
                    log.add(META["source"], sid, "register_unknown_district", district)
                    continue
                yield sid, code, name, LEVELS[typ], management
        finally:
            book.close()

    return build_types(rows(), META, log)
