"""Marshall Islands: SPC school locations from the Pacific Data Hub (see _pacific_spc.py)."""
from registers import _pacific_spc

META = _pacific_spc.metadata(
    "mh_spc", "MHL", "mhl", "Marshall Islands",
    notes="Operator from the Authority field.",
)
BOXES = [(160.0, 173.0, 4.0, 15.0)]


def fetch(refresh):
    _pacific_spc.fetch(META, refresh)


def build(log):
    return _pacific_spc.build(META, BOXES, log)
