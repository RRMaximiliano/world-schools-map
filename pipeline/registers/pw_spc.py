"""Palau: SPC school locations from the Pacific Data Hub (see _pacific_spc.py)."""
from registers import _pacific_spc

META = _pacific_spc.metadata(
    "pw_spc", "PLW", "plw", "Palau",
    notes="Public or private from the type field. Points the file says were copied from OpenStreetMap or Google Maps are dropped.",
)
BOXES = [(131.0, 135.0, 2.5, 8.3)]


def fetch(refresh):
    _pacific_spc.fetch(META, refresh)


def build(log):
    return _pacific_spc.build(META, BOXES, log)
