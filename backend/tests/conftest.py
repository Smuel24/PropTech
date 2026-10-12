import importlib
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / 'fixtures'


@pytest.fixture
def html_fincaraiz():
    """Página 1 real de FincaRaíz (congelada el 2026-08-31), envuelta en el
    <script> donde Next.js la incrusta."""
    next_data = (FIXTURES / 'fincaraiz' /
                 'pagina001.next_data.json').read_text(encoding='utf-8')
    return ('<html><script id="__NEXT_DATA__" type="application/json">'
            f'{next_data}</script></html>')


@pytest.fixture(autouse=True)
def aws_falso(monkeypatch):
    # Credenciales falsas: si algo escapa del mock de moto, falla en vez de
    # tocar la cuenta real.
    monkeypatch.setenv('AWS_ACCESS_KEY_ID', 'testing')
    monkeypatch.setenv('AWS_SECRET_ACCESS_KEY', 'testing')
    monkeypatch.setenv('AWS_DEFAULT_REGION', 'us-east-1')


@pytest.fixture
def sin_pausas(monkeypatch):
    monkeypatch.setattr('time.sleep', lambda _: None)


def importar_handler(modulo):
    """Importa (o reimporta) un handler. Hace falta porque leen variables de
    entorno y crean el cliente boto3 al importarse, y eso debe pasar dentro
    del mock de moto."""
    return importlib.reload(importlib.import_module(modulo))


def tiene_campo(anuncio, ruta):
    """True si el anuncio tiene el campo; `ruta` acepta puntos
    (`data.mnombrevisitor`), igual que CAMPOS_PII."""
    actual = anuncio
    for parte in ruta.split('.'):
        if not isinstance(actual, dict) or parte not in actual:
            return False
        actual = actual[parte]
    return True
