"""AEFE school locations in Cap-Vert."""
from registers import _aefe

COUNTRY = 'Cap-Vert'
META = _aefe.metadata(
    'cv_aefe', 'CPV', COUNTRY,
    'Two accredited French schools, in Sal Rei and Praia. Partner status does not establish management.',
)
BBOX = (-26, -22.5, 14.7, 17.4)
SCHOOLS = {
    'École française de Boa Vista': ('3960003B', 'primary', 'Not recorded'),
    'École internationale Les Alizés': ('3960001Z', 'multiple', 'Not recorded'),
}


def fetch(refresh):
    _aefe.fetch(META, refresh)


def build(log):
    return _aefe.build(META, COUNTRY, BBOX, SCHOOLS, log)
