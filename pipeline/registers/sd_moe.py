"""Sudan Ministry of Education and UNICEF school list, by COD-AB locality."""
from collections import Counter
from functools import lru_cache
import json
from zipfile import ZipFile

import openpyxl

import common
from registers import raw_dir
from registers._municipal import build_types, codes_at, polygon_index, words

WORKBOOK = "sudan-schools_hxl.xlsx"
WORKBOOK_URL = ("https://data.humdata.org/dataset/f1592eb8-576b-491c-b82c-98116563a571/resource/"
                f"8f39a8df-555a-4ceb-9983-82d286e232ab/download/{WORKBOOK}")
BOUNDARIES = "sdn_admin_boundaries.geojson.zip"
BOUNDARIES_URL = ("https://data.humdata.org/dataset/a66a4b6c-92de-4507-9546-aa1900474180/resource/"
                  f"018af991-4aa7-4043-a0d5-e429a55851fb/download/{BOUNDARIES}")
META = {
    "source": "sd_moe",
    "country_iso3": "SDN",
    "kind": "approximate",
    "name": "Sudan - Schools",
    "publisher": "Ministry of Education and UNICEF via HDX",
    "url": "https://data.humdata.org/dataset/sudan-schools",
    "download_urls": [WORKBOOK_URL, BOUNDARIES_URL],
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2021,
    "boundaries": {
        "name": "Sudan - Subnational Administrative Boundaries (COD-AB ADM2, v03)",
        "publisher": "Information Management Working Group (IMWG) and OCHA via HDX",
        "url": "https://data.humdata.org/dataset/cod-ab-sdn",
        "licence": "CC BY 3.0 IGO",
        "licence_url": "https://creativecommons.org/licenses/by/3.0/igo/legalcode",
    },
    "notes": ("School list with locality codes and no coordinates. Non-governmental is the only explicit "
              "ownership value. Unmatched schools are placed at approximate positions inside their localities."),
}


def fetch(refresh):
    directory = raw_dir(META)
    common.fetch(WORKBOOK_URL, directory / WORKBOOK, refresh=refresh, note=META["name"])
    common.fetch(BOUNDARIES_URL, directory / BOUNDARIES, refresh=refresh, note=META["boundaries"]["name"])
    _boundaries.cache_clear()


@lru_cache(maxsize=1)
def _boundaries():
    with ZipFile(raw_dir(META) / BOUNDARIES) as zipped:
        features = json.loads(zipped.read("sdn_admin2.geojson"))["features"]
    tree, codes = polygon_index(features, "adm2_pcode")
    assert len(set(codes)) == len(codes), "Sudan COD-AB locality codes must be unique"
    assert all(not geom.is_empty and geom.geom_type in {"Polygon", "MultiPolygon"} for geom in tree.geometries)
    return tree, codes, dict(zip(codes, tree.geometries))


def admin_codes(lat, lon):
    tree, codes, _ = _boundaries()
    return codes_at(tree, codes, lat, lon)


def admin_polygons():
    return _boundaries()[2]


def normalize(name):
    return " ".join(word for word in words(name) if word not in {"school", "schools", "مدرسة", "مدرسه"})


def build(log):
    counts = Counter()
    seen = set()

    def rows():
        book = openpyxl.load_workbook(raw_dir(META) / WORKBOOK, read_only=True, data_only=True)
        try:
            cells = book["Master File"].values
            header = next(cells)
            fields = ("School ID", "LOCCODE", "school_name_arabic", "school_name_english", "Status")
            indices = [header.index(field) for field in fields]
            assert next(cells)[indices[1]] == "#adm2+code", "Expected a HXL header"
            for line, row in enumerate(cells, 3):
                sid, code, name_ar, name_en, status = (str(row[i] or "").strip() for i in indices)
                counts["n_rows_read"] += 1
                if not sid:
                    counts["n_missing_id"] += 1
                    log.add(META["source"], f"row:{line}", "register_missing_source_id")
                    continue
                if sid in seen:
                    counts["n_repeated_id"] += 1
                    log.add(META["source"], sid, "register_repeated_source_id", f"workbook row {line}")
                    continue
                seen.add(sid)
                yield sid, code or None, name_ar or name_en, "unknown", status.casefold()
        finally:
            book.close()

    stats = build_types(rows(), META, log)
    return stats | {"n_rows_read": counts["n_rows_read"], "n_missing_id": counts["n_missing_id"],
                    "n_repeated_id": counts["n_repeated_id"]}
