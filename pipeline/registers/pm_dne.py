"""Saint Pierre and Miquelon's establishments in the French Annuaire de l'éducation."""
from registers import _dne_overseas

DEPARTMENT = "975"
META = _dne_overseas.metadata(
    "pm_dne", "SPM", "Saint-Pierre-et-Miquelon", DEPARTMENT,
    "The collège, lycée and vocational section at Émile Letournel share the same address and coordinates.",
)
BBOX = (-56.47, -56.05, 46.72, 47.17)


def fetch(refresh):
    _dne_overseas.fetch(META, refresh)


def build(log):
    return _dne_overseas.build(META, BBOX, DEPARTMENT, log,
                              campus_duplicates={"9750025D": "9750001C", "9750003E": "9750001C"})
