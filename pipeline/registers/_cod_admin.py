"""Read OCHA municipality codes and intersect school points with their boundaries."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import shapely
from pyogrio.raw import read


def read_admin3(path: Path, layer: str, fields: list[str], *, geometry: bool = False):
    meta, _, wkb, data = read(path, layer=layer, columns=fields, read_geometry=geometry)
    if meta["crs"] != "EPSG:4326":
        raise ValueError(f"{layer}: Expected WGS84 COD boundaries, got {meta['crs']}")
    columns = dict(zip(meta["fields"], data, strict=True))
    return [columns[field] for field in fields], wkb


def boundary_index(path: Path, layer: str) -> tuple[np.ndarray, shapely.STRtree]:
    (codes,), wkb = read_admin3(path, layer, ["adm3_pcode"], geometry=True)
    return codes, shapely.STRtree(shapely.from_wkb(wkb))


def point_codes(index: tuple[np.ndarray, shapely.STRtree], lat, lon) -> list:
    codes, tree = index
    points = shapely.points(np.asarray(lon, dtype=float), np.asarray(lat, dtype=float))
    point_indices, geometry_indices = tree.query(points, predicate="intersects")
    matches: dict[int, set[str]] = {}
    for i, code in zip(point_indices, codes[geometry_indices], strict=True):
        matches.setdefault(i, set()).add(code)
    return [next(iter(matches[i])) if len(matches.get(i, ())) == 1 else None for i in range(len(points))]
