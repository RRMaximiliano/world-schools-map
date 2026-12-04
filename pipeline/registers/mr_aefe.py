"""AEFE school locations in Mauritanie."""
from registers import _aefe

COUNTRY = 'Mauritanie'
META = _aefe.metadata(
    'mr_aefe', 'MRT', COUNTRY,
    'Nouakchott only. Gestion Directe indicates public operation by the French state agency. Partner status does not establish management.',
)
BBOX = (-17.2, -4.7, 14.6, 27.4)
SCHOOLS = {
    'École des cadres de Nouakchott': ('3360007G', 'primary', 'Not recorded'),
    'Les Prunelles': ('3360008H', 'primary', 'Not recorded'),
    'Lycée français Théodore-Monod': ('3360005E', 'multiple', 'Gestion Directe'),
    'Lycée Iman': ('3360010K', 'primary', 'Not recorded'),
    'Lycée les Méharées': ('3360009J', 'primary', 'Not recorded'),
    'Lycée MonAfrique': ('3360011L', 'primary', 'Not recorded'),
}


def fetch(refresh):
    _aefe.fetch(META, refresh)


def build(log):
    return _aefe.build(META, COUNTRY, BBOX, SCHOOLS, log)
