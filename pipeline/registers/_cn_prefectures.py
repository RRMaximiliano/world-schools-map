"""Shared pieces for Chinese type-only registers matched within prefecture-level cities.

The only open county-level polygons for China are geoBoundaries' CHN ADM2 layer (PDDL), whose units predate today's
counties (see cn_zhejiang). Type-only modules therefore match within a prefecture-level city, built as the union of the
old county polygons that make it up. The boundary file is the one cn_zhejiang downloads, kept in its raw folder.
"""
from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache

import numpy as np
import shapely

import common
from registers import cn_zhejiang, raw_dir


def fetch_bounds(refresh: bool) -> None:
    common.fetch(cn_zhejiang.URL_BOUNDS, raw_dir(cn_zhejiang.META) / cn_zhejiang.FILE_BOUNDS, refresh=refresh,
                 note="geoBoundaries CHN ADM2 (county-level, PDDL), snapshot 1c423398")


@lru_cache(maxsize=None)
def _tree(prefectures: tuple):
    layer = json.loads((raw_dir(cn_zhejiang.META) / cn_zhejiang.FILE_BOUNDS).read_text(encoding="utf-8"))
    shapes = {f["properties"]["shapeID"]: shapely.geometry.shape(f["geometry"]) for f in layer["features"]}
    missing = [i for _, ids in prefectures for i in ids if i not in shapes]
    assert not missing, f"shapeIDs not in the boundary file: {missing}"
    codes = [c for c, _ in prefectures]
    geoms = [shapely.union_all([shapes[i] for i in ids]) for _, ids in prefectures]
    return np.array(codes, dtype=object), shapely.STRtree(geoms)


def admin_codes(prefectures: dict, lat, lon) -> list:
    """Prefecture code of the polygon union containing each point, else None; a border point takes the lowest code."""
    codes, tree = _tree(tuple((c, tuple(prefectures[c])) for c in sorted(prefectures)))
    pts = shapely.points(np.asarray(lon, dtype=float), np.asarray(lat, dtype=float))
    out: list = [None] * len(pts)
    pi, gi = tree.query(pts, predicate="intersects")
    for p, c in sorted(zip(pi.tolist(), codes[gi].tolist())):
        if out[p] is None:
            out[p] = c
    return out


def normalize(name, province: str) -> str:
    """Full width to half width (NFKC), punctuation and spaces removed, a leading province name removed."""
    s = unicodedata.normalize("NFKC", name or "")
    return re.sub(r"[\W_]+", "", s).removeprefix(province)


def normalize_loose(name, province: str) -> str:
    """Also drop bracketed text and leading city, county or district names; keys under four characters give none."""
    s = cn_zhejiang.PAREN.sub("", unicodedata.normalize("NFKC", name or ""))
    s = re.sub(r"[\W_]+", "", s).removeprefix(province)
    s = cn_zhejiang.ADMIN_PREFIX.sub("", s)
    return s if len(s) >= 4 else ""
