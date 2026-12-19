"""Solomon Islands: SPC school locations from the Pacific Data Hub (see _pacific_spc.py)."""
from registers import _pacific_spc

META = _pacific_spc.metadata(
    "sb_spc", "SLB", "slb", "Solomon Islands",
    notes="Locations only: no operator field. Kindergartens (about a third of the file) are dropped.",
)
BOXES = [(155.4, 170.5, -12.5, -4.4)]


def fetch(refresh):
    _pacific_spc.fetch(META, refresh)


def build(log):
    return _pacific_spc.build(META, BOXES, log)
