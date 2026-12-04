"""French Polynesia's 2023 DGEE school locations, published on its ArcGIS service."""
from urllib.parse import urlencode

import common
from registers import raw_dir
from registers._point_rows import build_points

SERVICE = ("https://services.arcgis.com/L4H4rU26VyhEF588/ArcGIS/rest/services/"
           "Etablissements_scolaires_PF/FeatureServer/1")
URL = SERVICE + "/query?" + urlencode({
    "where": "1=1",
    "outFields": "OBJECTID,Etablissem,Etabliss_1,DEGRE,Direction,Enseigneme,TypeMAP,Type,Commune,Ile,UAI,MULTI_UAI",
    "outSR": 4326,
    "f": "geojson",
})
FILE = "etablissements-scolaires-2023.geojson"
META = {
    "source": "pf_dgee",
    "country_iso3": "PYF",
    "name": "Établissements scolaires de la Polynésie française",
    "publisher": "Direction générale de l’éducation et des enseignements (DGEE), Polynésie française",
    "url": "https://www.arcgis.com/home/item.html?id=e199b15fadc54d2ca10ebb9981e347ef",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2023,
    "coverage": "schools in the 2023 education directorate layer",
    "notes": ("The ArcGIS item attributes the original school-map data to DGEE and dates to September 2023. "
              "Includes lower-secondary vocational CJA and CETAD sites, with school programmes at the same "
              "campus collapsed. UAI can be shared by distinct campuses, so the layer's object ID is used. "
              "Religious networks are identified through Direction; the layer gives no contract/funding field."),
}
BBOX = (-155.0, -134.0, -28.1, -7.5)
LEVELS = {
    "PRIMAIRE": "primary", "ELEMENTAIRE": "primary", "COLLEGE": "secondary", "LYCEE": "secondary",
    "CJA": "secondary", "CETAD": "secondary", "GOD": "secondary", "ENS. SPECIALISE": "unknown",
}
NON_SITES = {
    "CHPF - CENTRE MERE & ENFANT", "CLASSE - CHPF TAAONE", "CSHS HANDICAPES SENSORIELS",
    "ENS. ITINERANTS SPE. - CIRCO ASH",
}
# CETAD programmes at their collège, and primary/secondary records at combined campuses.
CAMPUS_DUPLICATES = {3: 52, 4: 56, 5: 57, 6: 65, 7: 68, 8: 72, 9: 79, 10: 84, 331: 61, 266: 82}


def fetch(refresh):
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=1, timeout=60, note=META["name"])


def build(log):
    data = common.read_json(raw_dir(META) / FILE)
    features = data["features"]
    assert features and not data.get("exceededTransferLimit"), "French Polynesia school layer is empty or truncated"

    def rows():
        for feature in features:
            props = feature["properties"]
            oid = props["OBJECTID"]
            sid = str(oid)
            label = props["Etablissem"]
            name = props["Etabliss_1"].strip()
            typ = props["TypeMAP"]
            preschool_site = (name.startswith("ECOLE MATERNELLE") or " - SITE MATERNELLE" in name
                              or " - SITE ECOLE MATERNELLE" in name)
            if (typ not in LEVELS or preschool_site or label in NON_SITES
                    or label.startswith("ULE PENITENTIAIRE")):
                log.add(META["source"], sid, "register_out_of_scope", f"{typ}: {label}")
                continue
            if oid in CAMPUS_DUPLICATES:
                log.add(META["source"], sid, "register_collapsed_to_site", f"{label} → {CAMPUS_DUPLICATES[oid]}")
                continue
            level = "multiple" if oid == 82 else LEVELS[typ]
            ownership = f"{props['Enseigneme']}|{props['Direction']}"
            lon, lat = (feature["geometry"] or {}).get("coordinates", (None, None))[:2]
            yield sid, name, level, ownership, lat, lon

    return build_points(rows(), META, BBOX, log)
