"""Tonga: SPC school locations from the Pacific Data Hub (see _pacific_spc.py)."""
from registers import _pacific_spc

META = _pacific_spc.metadata(
    "to_spc", "TON", "ton", "Tonga",
    notes="Locations only: no operator field (name prefixes such as GPS are not used to classify).",
)
BOXES = [(-176.5, -173.5, -22.5, -15.4)]


def fetch(refresh):
    _pacific_spc.fetch(META, refresh)


def build(log):
    return _pacific_spc.build(META, BOXES, log)
