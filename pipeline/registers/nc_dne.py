"""New Caledonia's establishments in the French Annuaire de l'éducation."""
from registers import _dne_overseas

DEPARTMENT = "988"
META = _dne_overseas.metadata(
    "nc_dne", "NCL", "Nouvelle-Calédonie", DEPARTMENT,
    "Includes primary schools with coordinates. Several secondary and special-education sites lack coordinates. "
    "The Wani vocational programme shares the collège's UAI and location.",
)
META["coverage"] = "schools with coordinates in the national directory"
BBOX = (163.4, 168.3, -23.2, -19.3)


def fetch(refresh):
    _dne_overseas.fetch(META, refresh)


def build(log):
    return _dne_overseas.build(
        META, BBOX, DEPARTMENT, log,
        campus_duplicates={("9830418M", "Lycée professionnel ALP de Houaïlou"): "9830418M (Collège de Wani)"},
    )
