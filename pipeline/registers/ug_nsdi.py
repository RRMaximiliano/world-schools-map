"""Uganda: national school locations and ownership from the Uganda NSDI Geoportal (AFRICON EMIS 2004)."""
from __future__ import annotations

import math
from zipfile import ZipFile

import pyogrio.raw
import shapely

import common
from common import DropLog
from registers import raw_dir
from registers._point_rows import build_points

BASE = "https://ugnsdigeoportal.com/shape_files/"
FILES = [
    ("UgandaSchoolsPrimaryEducation29.zip", "primary"),
    ("UgandaSchoolsSecondaryEducation28.zip", "secondary"),
    ("UgandaSchoolsPostPrimaryEducation27.zip", "secondary"),
]
URLS = [BASE + f for f, _ in FILES]

META = {
    "source": "ug_nsdi",
    "country_iso3": "UGA",
    "name": "Uganda Schools Primary, Secondary and Post-Primary Education (AFRICON EMIS 2004)",
    "publisher": "Uganda National Planning Authority (NSDI Geoportal) / Ministry of Education and Sports (AFRICON EMIS)",
    "url": "https://ugnsdigeoportal.com/sector/education/shapefiles",
    "download_urls": URLS,
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2004,
    "coverage": "schools in the 2004 EMIS spatial inventory",
    "notes": ("Official Uganda NSDI Geoportal shapefiles (Primary, Secondary and Post-Primary vocational/technical; "
              "Non-Formal, Other and Tertiary layers excluded). Shapefile geometries are in Arc 1960 / UTM zone 36N "
              "(EPSG:21096) and transformed to WGS 84 using the 3-parameter Uganda datum shift (dx=-160, dy=-6, "
              "dz=-302 m), matching recorded WGS 84 LON/LAT to 0.00 m. Closed, abandoned and unlocated schools are "
              "dropped. Complements the 2016 type-only ug_moes register."),
}

BBOX = (29.5, 35.1, -1.6, 4.3)
INACTIVE_PREFIXES = ("c)", "d)", "e)")


def arc1960_utm36n_to_wgs84(easting: float, northing: float) -> tuple[float, float]:
    """Convert Arc 1960 / UTM zone 36N (EPSG:21096) metres to WGS 84 (lon, lat) degrees."""
    a = 6378249.145
    f = 1.0 / 293.465
    e2 = 2 * f - f * f
    ep2 = e2 / (1 - e2)
    k0 = 0.9996
    x = easting - 500000.0
    M = northing / k0
    mu = M / (a * (1 - e2 / 4 - 3 * e2 * e2 / 64 - 5 * e2 * e2 * e2 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    phi1 = (
        mu
        + (3 * e1 / 2 - 27 * e1**3 / 32) * math.sin(2 * mu)
        + (21 * e1**2 / 16 - 55 * e1**4 / 32) * math.sin(4 * mu)
        + (151 * e1**3 / 96) * math.sin(6 * mu)
        + (1097 * e1**4 / 512) * math.sin(8 * mu)
    )
    sp, cp, tp = math.sin(phi1), math.cos(phi1), math.tan(phi1)
    N1 = a / math.sqrt(1 - e2 * sp * sp)
    R1 = a * (1 - e2) / (1 - e2 * sp * sp) ** 1.5
    T1 = tp * tp
    C1 = ep2 * cp * cp
    D = x / (N1 * k0)
    lat_a = phi1 - (N1 * tp / R1) * (
        D**2 / 2
        - (5 + 3 * T1 + 10 * C1 - 4 * C1**2 - 9 * ep2) * D**4 / 24
        + (61 + 90 * T1 + 298 * C1 + 45 * T1**2 - 252 * ep2 - 3 * C1**2) * D**6 / 720
    )
    lon_a = math.radians(33.0) + (
        D
        - (1 + 2 * T1 + C1) * D**3 / 6
        + (5 - 2 * C1 + 28 * T1 - 3 * C1**2 + 8 * ep2 + 24 * T1**2) * D**5 / 120
    ) / cp

    sa, ca = math.sin(lat_a), math.cos(lat_a)
    N = a / math.sqrt(1 - e2 * sa * sa)
    X = N * ca * math.cos(lon_a) - 160.0
    Y = N * ca * math.sin(lon_a) - 6.0
    Z = N * (1 - e2) * sa - 302.0

    aw = 6378137.0
    fw = 1.0 / 298.257223563
    ew2 = 2 * fw - fw * fw
    p = math.hypot(X, Y)
    lon_w = math.atan2(Y, X)
    lat_w = math.atan2(Z, p * (1 - ew2))
    for _ in range(5):
        sw = math.sin(lat_w)
        Nw = aw / math.sqrt(1 - ew2 * sw * sw)
        lat_w = math.atan2(Z + ew2 * Nw * sw, p)
    return math.degrees(lon_w), math.degrees(lat_w)


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for fname, _ in FILES:
        common.fetch(BASE + fname, d / fname, refresh=refresh, note=f"Uganda NSDI {fname}")


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)

    def rows():
        seen_site = set()
        for fname, level in FILES:
            zpath = d / fname
            with ZipFile(zpath) as zf:
                shp = next(n for n in zf.namelist() if n.endswith(".shp"))
            meta, _, geom, fields = pyogrio.raw.read(
                f"/vsizip/{zpath}/{shp}",
                columns=["OBJECTID_1", "RECID", "DISPEMISNO", "SCHOOLNAME", "SCHOOLOWNE", "SCHOOLDESC", "LON", "LAT"],
            )
            names = list(meta["fields"])
            col = {c: fields[names.index(c)] for c in names}
            pts = shapely.from_wkb(geom)
            xs, ys = shapely.get_x(pts), shapely.get_y(pts)
            tag = fname.replace("UgandaSchools", "").replace("Education", "").split(".")[0].lower()

            for i in range(len(xs)):
                recid = col["RECID"][i]
                oid = col["OBJECTID_1"][i]
                sid = f"{tag}:{int(recid) if recid is not None else int(oid)}"
                desc = str(col["SCHOOLDESC"][i] or "").strip()
                if desc.lower().startswith(INACTIVE_PREFIXES):
                    log.add(src, sid, "register_inactive", desc)
                    continue
                name = " ".join(str(col["SCHOOLNAME"][i] or "").split())
                owner = str(col["SCHOOLOWNE"][i] or "").strip() or "Unknown"
                attr_lon = float(col["LON"][i] or 0.0)
                attr_lat = float(col["LAT"][i] or 0.0)
                if abs(attr_lon) > 1.0 and abs(attr_lat) > 0.001:
                    lon, lat = attr_lon, attr_lat
                elif math.isfinite(float(xs[i])) and math.isfinite(float(ys[i])):
                    lon, lat = arc1960_utm36n_to_wgs84(float(xs[i]), float(ys[i]))
                else:
                    lon, lat = None, None
                site_key = (name.casefold(), round(lat, 5) if lat is not None else None,
                            round(lon, 5) if lon is not None else None)
                if name and lat is not None and site_key in seen_site:
                    log.add(src, sid, "register_collapsed_to_site", name)
                    continue
                seen_site.add(site_key)
                yield sid, name, level, owner, lat, lon

    return build_points(rows(), META, BBOX, log)
