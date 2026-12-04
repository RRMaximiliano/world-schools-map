"""DR Congo: GRID3 COD Schools v1.0 (five provinces), via HDX."""
from __future__ import annotations

import pyogrio.raw
import shapely

import common
from common import DropLog
from registers import raw_dir
from registers._point_rows import build_points

URL = (
    "https://data.humdata.org/dataset/31d386cc-2a4d-46e3-aa80-8b4949e35fac/resource/"
    "37814692-c453-48e7-b392-75ca7db4becf/download/grid3_cod_schools_v1_0.gpkg"
)
FILE = "grid3_cod_schools_v1_0.gpkg"

META = {
    "source": "cd_grid3",
    "country_iso3": "COD",
    "name": "GRID3 COD - Schools v1.0",
    "publisher": "CIESIN (Columbia University) and Ministère de la Santé Publique, Hygiène et Prévention, DRC (GRID3 via HDX)",
    "url": "https://data.humdata.org/dataset/grid3-cod-schools-v1-0",
    "download_urls": [URL],
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2021,
    "coverage": "five provinces (Haut-Katanga, Kasaï, Kasaï-Oriental, Kinshasa and Lomami)",
    "notes": ("GRID3 field-collected operational school points (source='GRID3' for all records; not derived "
              "from OpenStreetMap) covering five DRC provinces. No management field is included, so schools "
              "carry type unknown unless matched to an OpenStreetMap school with a type. Pre-primary-only "
              "schools (Ecole Maternelle) are dropped."),
}

BBOX = (12.1, 31.4, -13.5, 5.5)
LEVELS = {
    "Ecole Primaire": "primary",
    "Ecole Secondaire": "secondary",
    "Ecole": "unknown",
}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note=META["name"])


def build(log: DropLog) -> dict:
    src = META["source"]
    meta, _, geom, fields = pyogrio.raw.read(
        raw_dir(META) / FILE,
        columns=["grid3id", "ecole", "ecoletype", "source"],
    )
    assert meta["crs"] == "EPSG:4326", f"{src}: unexpected CRS {meta['crs']}"
    names = list(meta["fields"])
    pts = shapely.from_wkb(geom)
    lons = shapely.get_x(pts)
    lats = shapely.get_y(pts)
    gids = fields[names.index("grid3id")]
    ecoles = fields[names.index("ecole")]
    etypes = fields[names.index("ecoletype")]
    sources = fields[names.index("source")]

    def rows():
        for sid, name, etype, rec_src, lat, lon in zip(gids, ecoles, etypes, sources, lats, lons, strict=True):
            sid = str(sid).strip()
            if str(rec_src or "").strip().upper() == "OSM":
                log.add(src, sid, "register_out_of_scope", "OSM-derived record excluded")
                continue
            level = LEVELS.get(str(etype or "").strip())
            if level is None:
                log.add(src, sid, "register_out_of_scope", str(etype))
                continue
            clean_name = " ".join(str(name or "").split())
            yield sid, clean_name, level, "Not recorded", float(lat), float(lon)

    return build_points(rows(), META, BBOX, log)
