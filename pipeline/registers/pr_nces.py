"""Puerto Rico: public schools from the NCES EDGE geocode file 2024-25 (see _nces_territory)."""
from __future__ import annotations

from common import DropLog
from registers import _nces_territory as t

META = t.meta("pr_nces", "PRI", "Puerto Rico")
BBOX = (-68.0, -65.2, 17.8, 18.6)   # Puerto Rico incl. Vieques, Culebra and Mona


def fetch(refresh: bool) -> None:
    t.fetch(META, refresh)


def build(log: DropLog) -> dict:
    return t.build(META, "PR", BBOX, log)
