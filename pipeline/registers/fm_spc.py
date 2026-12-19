"""Federated States of Micronesia: SPC school locations from the Pacific Data Hub (see _pacific_spc.py)."""
from registers import _pacific_spc

META = _pacific_spc.metadata(
    "fm_spc", "FSM", "fsm", "Federated States of Micronesia",
    notes="Public or private from the School Typ field.",
)
BOXES = [(137.5, 163.5, 0.5, 10.5)]


def fetch(refresh):
    _pacific_spc.fetch(META, refresh)


def build(log):
    return _pacific_spc.build(META, BOXES, log)
