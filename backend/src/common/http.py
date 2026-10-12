"""Descarga de páginas de los portales, compartida por todas las Lambdas."""

import requests

# User-Agent identificable: si el portal quiere contactarnos o bloquearnos,
# sabe quiénes somos. Nunca nos hacemos pasar por un navegador.
USER_AGENT = 'EAFIT-SI4002-research-bot (samumoe2401@gmail.com)'
TIMEOUT_SEGUNDOS = 20

_session = requests.Session()
_session.headers.update({
    'User-Agent': USER_AGENT
})


def descargar(url):
    respuesta = _session.get(url, timeout=TIMEOUT_SEGUNDOS)
    respuesta.raise_for_status()
    return respuesta.text
