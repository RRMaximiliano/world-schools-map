"""Guam: public schools from the NCES EDGE geocode file 2024-25 (see _nces_territory)."""
from __future__ import annotations

from common import DropLog
from registers import _nces_territory as t

META = t.meta("gu_nces", "GUM", "Guam")
BBOX = (144.5, 145.1, 13.1, 13.8)   # Guam


def fetch(refresh: bool) -> None:
    t.fetch(META, refresh)


def build(log: DropLog) -> dict:
    return t.build(META, "GU", BBOX, log)
