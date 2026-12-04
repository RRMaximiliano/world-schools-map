"""Argentina's provincial school at Base Esperanza, under Antarctica's map code."""
from urllib.parse import urlencode

import common
from registers import raw_dir
from registers._point_rows import build_points

API = "https://apis.datos.gob.ar/georef/api/v2.0/establecimientos-educativos"
URL = API + "?" + urlencode({"departamento": "94028", "campos": "completo", "max": 100})
FILE = "georef-antartida-2026-12-04.json"
META = {
    "source": "aq_georef",
    "country_iso3": "ATA",
    "name": "Mapa Educativo Nacional via Georef — Base Esperanza",
    "publisher": "Secretaría de Educación and Georef, Argentina",
    "url": "https://mapa.educacion.gob.ar/legajo/940011700",
    "download_urls": [URL],
    "licence": "Not stated (Georef school extract)",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "Argentina's Base Esperanza school only",
    "notes": ("Georef filters to education establishments in department 94028, Antártida Argentina. "
              "Tierra del Fuego's education ministry confirms primary teaching at this campus. "
              "Natural Earth codes the location as ATA, and ar_padron drops it outside Argentina's bbox."),
}
BBOX = (-180.0, 180.0, -90.0, -63.1)


def fetch(refresh):
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=1, timeout=60, note=META["name"])


def build(log):
    data = common.read_json(raw_dir(META) / FILE)
    schools = data["establecimientos_educativos"]
    assert schools and len(schools) == data["total"], "Antarctica Georef extract is empty or truncated"

    def rows():
        for school in schools:
            sid = school["id"]
            if sid != "940011700":
                log.add(META["source"], sid, "register_unverified_current_school", school["nombre"])
                continue
            point = school["centroide"]
            yield sid, school["nombre"], "primary", school["gestion"], point["lat"], point["lon"]

    return build_points(rows(), META, BBOX, log)
