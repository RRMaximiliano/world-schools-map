"""AEFE school locations in Monaco."""
from registers import _aefe

COUNTRY = 'Monaco'
META = _aefe.metadata(
    'mc_aefe', 'MCO', COUNTRY,
    "School sector follows Monaco's official 2025 education guide. Preschool-only institutions and the old Collège Charles-III point are excluded.",
)
BBOX = (7.4, 7.45, 43.72, 43.76)
SCHOOLS = {
    'Cours Saint-Maur': ('1380010L', 'primary', 'Privé sous contrat'),
    'École de Fontvieille': ('1380014R', 'primary', 'Public'),
    'École de la Condamine': ('1380009K', 'primary', 'Public'),
    'École des Révoires': ('1380013P', 'primary', 'Public'),
    'École Saint-Charles': ('1380008J', 'primary', 'Public'),
    "Établissement François-d'Assise-Nicolas-Barré": ('1380016T', 'multiple', 'Privé sous contrat'),
    'Lycée Albert-1er': ('1380001B', 'secondary', 'Public'),
    'Lycée Rainier-III': ('1380017U', 'secondary', 'Public'),
}

OMISSIONS = {
    'Collège Charles-III': ('register_unverified_current_coordinates', 'College moved to new premises in 2024'),
    'École des Carmes': ('register_out_of_scope', 'Maternelle only'),
    'École du Parc': ('register_out_of_scope', 'Maternelle only'),
    'École Stella': ('register_out_of_scope', 'Maternelle only'),
}


def fetch(refresh):
    _aefe.fetch(META, refresh)


def build(log):
    return _aefe.build(META, COUNTRY, BBOX, SCHOOLS, log, omissions=OMISSIONS)
