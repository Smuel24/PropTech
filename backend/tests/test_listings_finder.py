import json
from datetime import date

import boto3
import pytest
from moto import mock_aws

from tests.conftest import FIXTURES, importar_handler

BUSQUEDAS = [
    {
        'operacion': 'venta',
        'tipo': 'apartamentos',
        'ciudad': 'medellin',
    },
    {
        'operacion': 'arriendo',
        'tipo': 'casas',
        'ciudad': 'bello',
    },
]


@pytest.fixture
def entorno(monkeypatch, sin_pausas):
    with mock_aws():
        sqs = boto3.client('sqs')
        queue_url = sqs.create_queue(QueueName='pages-to-scrape')['QueueUrl']
        monkeypatch.setenv('PAGES_TO_SCRAPE_QUEUE_URL', queue_url)
        monkeypatch.setenv('MAX_PAGES', '12')
        monkeypatch.setenv('MAX_BUSQUEDAS', '100')
        monkeypatch.setattr('src.common.portales.fincaraiz.listar_busquedas',
                            lambda descargar: BUSQUEDAS)
        handler = importar_handler('src.listings_finder.handler')
        yield handler, sqs, queue_url


def _mensajes(sqs, queue_url):
    mensajes = []
    while True:
        lote = sqs.receive_message(QueueUrl=queue_url,
                                   MaxNumberOfMessages=10).get('Messages', [])
        if not lote:
            return mensajes
        mensajes += [json.loads(m['Body']) for m in lote]
        for m in lote:
            sqs.delete_message(QueueUrl=queue_url,
                               ReceiptHandle=m['ReceiptHandle'])


def test_encola_hasta_max_pages_por_busqueda(entorno, html_fincaraiz,
                                             monkeypatch):
    handler, sqs, queue_url = entorno
    monkeypatch.setattr(handler, 'descargar', lambda url: html_fincaraiz)

    handler.handler({
        'portal': 'fincaraiz'
    }, None)

    mensajes = _mensajes(sqs, queue_url)
    # El portal dice 507 páginas, pero MAX_PAGES=12 -> 12 por búsqueda.
    assert len(mensajes) == 2 * 12
    paginas_medellin = sorted(m['pagina']
                              for m in mensajes
                              if m['busqueda']['ciudad'] == 'medellin')
    assert paginas_medellin == list(range(1, 13))
    assert {m['portal']
            for m in mensajes} == {'fincaraiz'}
    assert len({m['fecha']
                for m in mensajes}) == 1


def test_si_una_busqueda_falla_sigue_con_las_demas_y_luego_falla(
        entorno, html_fincaraiz, monkeypatch):
    handler, sqs, queue_url = entorno

    def descargar(url):
        if 'bello' in url:
            raise ConnectionError('portal caído')
        return html_fincaraiz

    monkeypatch.setattr(handler, 'descargar', descargar)

    with pytest.raises(RuntimeError, match='1 búsquedas fallaron'):
        handler.handler({
            'portal': 'fincaraiz'
        }, None)

    ciudades = {m['busqueda']['ciudad']
                for m in _mensajes(sqs, queue_url)}
    assert ciudades == {'medellin'}


def test_portal_sin_paginacion_encola_una_pagina_sin_descargar(
        entorno, monkeypatch):
    handler, sqs, queue_url = entorno
    descargas = []
    monkeypatch.setattr(handler, 'descargar', descargas.append)

    handler.handler({
        'portal': 'metrocuadrado'
    }, None)

    mensajes = _mensajes(sqs, queue_url)
    assert len(mensajes) == 20  # 2 operaciones x 2 tipos x 5 ciudades
    assert {m['pagina']
            for m in mensajes} == {1}
    assert not descargas


def test_ciencuadras_saca_las_busquedas_del_sitemap(entorno, monkeypatch):
    handler, sqs, queue_url = entorno
    sitemap = (FIXTURES / 'ciencuadras' /
               'sitemap-venta-medellin.xml').read_text(encoding='utf-8')
    monkeypatch.setattr(handler, 'descargar', lambda url: sitemap)

    handler.handler({
        'portal': 'ciencuadras'
    }, None)

    mensajes = _mensajes(sqs, queue_url)
    assert len(mensajes) == 3 * 2 * 5  # ver test_ciencuadras.py
    assert all(m['busqueda']['ruta'].endswith(('/apartamento', '/casa'))
               for m in mensajes)


def test_con_muchas_busquedas_toma_un_bloque_distinto_cada_dia(
        entorno, monkeypatch):
    handler, _, _ = entorno
    monkeypatch.setattr(handler, 'MAX_BUSQUEDAS', 3)
    busquedas = list(range(10))

    hoy = handler._rotar(busquedas, date(2026, 10, 12))  # pylint: disable=protected-access
    manana = handler._rotar(busquedas, date(2026, 10, 13))  # pylint: disable=protected-access

    assert len(hoy) == len(manana) == 3
    assert hoy != manana
    # Días seguidos toman bloques consecutivos: con 10 búsquedas y bloques
    # de 3, en 4 días se recorren todas.
    vistas = set()
    for dia in range(12, 16):
        vistas |= set(handler._rotar(busquedas, date(2026, 10, dia)))  # pylint: disable=protected-access
    assert vistas == set(busquedas)
