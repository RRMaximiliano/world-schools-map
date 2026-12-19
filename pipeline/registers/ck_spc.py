"""Cook Islands: SPC school locations from the Pacific Data Hub (see _pacific_spc.py)."""
from registers import _pacific_spc

META = _pacific_spc.metadata(
    "ck_spc", "COK", "cok", "Cook Islands",
    notes="Locations only: no operator field.",
)
BOXES = [(-166.5, -157.0, -22.5, -8.5)]


def fetch(refresh):
    _pacific_spc.fetch(META, refresh)


def build(log):
    return _pacific_spc.build(META, BOXES, log)
