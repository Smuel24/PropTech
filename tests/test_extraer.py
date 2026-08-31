"""Tests de la extracción de campos, con un archivo FIJO guardado (sin red).

Si FincaRaíz cambia la forma del JSON, o rompemos `extraer_anuncio`, estos
tests fallan. El fixture es una página real congelada el 2026-08-31.
"""

from __future__ import annotations

import json
from pathlib import Path

from scrape import anuncios_de_next_data, extraer_anuncio

FIXTURE = Path(__file__).parent / "fixtures" / "pagina001.next_data.json"


def _anuncios():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return anuncios_de_next_data(data)


def test_la_pagina_trae_21_anuncios():
    assert len(_anuncios()) == 21


def test_extrae_los_9_campos_del_primer_anuncio():
    fila = extraer_anuncio(_anuncios()[0])
    assert fila == {
        "id": 5399371,
        "url": "https://www.fincaraiz.com.co/proyectos-vivienda/contree-las-palmas-apartamentos-en-venta-en-el-poblado-medellin/5399371",
        "titulo": "Contree Las Palmas, Apartamentos en Venta en El Poblado, Medellín",
        "precio": 1125585055,
        "area_m2": 87,
        "habitaciones": 2,
        "banos": 2,
        "barrio": "El Poblado",
        "tipo": "Apartamento",
        "fecha": "2020-03-12",
    }


def test_precio_es_numero_no_texto():
    for fila in map(extraer_anuncio, _anuncios()):
        assert isinstance(fila["precio"], int)


def test_ningun_anuncio_pierde_campos_clave():
    for fila in map(extraer_anuncio, _anuncios()):
        for campo in ("id", "url", "precio", "barrio", "tipo"):
            assert fila[campo], f"anuncio {fila['id']} sin {campo}"
