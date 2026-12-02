"""Natural Earth country boundaries: loading, code harmonisation, point-in-country assignment."""
from __future__ import annotations

import numpy as np
import pyogrio.raw
import shapely

from common import RAW

NE_FIELDS = ["ADM0_A3", "ISO_A3", "ISO_A3_EH", "WB_A3", "NAME", "NAME_LONG", "TYPE", "SOVEREIGNT", "CONTINENT"]

# Natural Earth units whose World Bank code differs from NE's WB_A3 field or is missing (-99).
# Key: NE ADM0_A3. Value: World Bank code. Only applied when WB_A3 does not already match.
NE_TO_WB_OVERRIDE = {
    "KOS": "XKX",  # Kosovo
    "SDS": "SSD",  # South Sudan
    "PSX": "PSE",  # Palestine -> West Bank and Gaza
    "JEY": "CHI",  # Jersey   -> Channel Islands (World Bank reports the two together)
    "GGY": "CHI",  # Guernsey -> Channel Islands
}


def iso3_of(rec: dict) -> str:
    """Country code used across the project: ISO 3166-1 alpha-3 where NE has one, else NE's ADM0_A3."""
    for k in ("ISO_A3_EH", "ISO_A3"):
        v = rec.get(k)
        if v and v != "-99":
            return v
    return rec["ADM0_A3"]


def load_ne(scale: str = "50m"):
    """Return (records, geometries) for Natural Earth admin-0 countries at 10m or 50m."""
    path = RAW / "naturalearth" / f"ne_{scale}_admin_0_countries.zip"
    meta, _fids, geom, fields = pyogrio.raw.read(path, columns=NE_FIELDS)
    names = list(meta["fields"])
    recs = []
    for i in range(len(geom)):
        r = {n: (fields[j][i] if fields[j][i] is not None else "") for j, n in enumerate(names)}
        r["iso3"] = iso3_of(r)
        # Candidate World Bank codes in priority order; 02_countries.py keeps the first that the World Bank uses.
        # (NE's WB_A3 field still carries some retired codes, e.g. ROM, ZAR, TMP, ADO.)
        cands = [NE_TO_WB_OVERRIDE.get(r["ADM0_A3"], ""), r["iso3"], r.get("WB_A3", "")]
        r["wb_candidates"] = [c for c in cands if c and c != "-99"]
        recs.append(r)
    geoms = shapely.from_wkb(geom)
    return recs, geoms


def assign_country(lat: np.ndarray, lon: np.ndarray, recs, geoms, max_dist_deg: float = 0.1):
    """Assign each point to the Natural Earth unit containing it.

    Points that fall in no polygon (mostly on coasts, where 1:10m outlines cut off piers and small islands) take the
    nearest unit within max_dist_deg degrees (about 11 km at the equator). Returns (iso3 array, method array) where
    method is 'within', 'nearest' or 'none'.
    """
    pts = shapely.points(lon, lat)
    tree = shapely.STRtree(geoms)
    n = len(pts)
    idx = np.full(n, -1, dtype=np.int64)
    method = np.full(n, "none", dtype=object)
    pi, gi = tree.query(pts, predicate="within")
    # A point on a shared border can match two units: keep the lowest geometry index (deterministic).
    order = np.lexsort((gi, pi))
    pi, gi = pi[order], gi[order]
    first = np.unique(pi, return_index=True)[1]
    idx[pi[first]] = gi[first]
    method[pi[first]] = "within"
    miss = np.where(idx < 0)[0]
    if len(miss):
        mi, mg = tree.query_nearest(pts[miss], max_distance=max_dist_deg, all_matches=False, return_distance=False)
        idx[miss[mi]] = mg
        method[miss[mi]] = "nearest"
    iso = np.array([recs[i]["iso3"] if i >= 0 else "" for i in idx], dtype=object)
    return iso, method
