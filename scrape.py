"""Scraper de FincaRaíz: baja las páginas de resultados y guarda SOLO los
campos que necesitamos, en CSV.

Uso:
    python scrape.py                 # 95 páginas (~2000 anuncios)
    python scrape.py --paginas 3     # prueba corta
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import time
from datetime import date
from pathlib import Path

from playwright.sync_api import sync_playwright

# Búsqueda: apartamentos en venta, Medellín. Paginación por ruta:
# página 1 = URL base ; página N = base + "/paginaN".
SITIO = "https://www.fincaraiz.com.co"
BASE_URL = f"{SITIO}/venta/apartamentos/medellin/antioquia"

USER_AGENT = "EAFIT-SI4002-research-bot (samumoe2401@gmail.com)"
DELAY_SEGUNDOS = 4  # pausa base entre peticiones (+ jitter)

# Bloque de datos que Next.js incrusta en el HTML.
NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)

CAMPOS = ["id", "url", "titulo", "precio", "area_m2", "habitaciones",
          "banos", "barrio", "tipo", "fecha"]


def url_de_pagina(n: int) -> str:
    return BASE_URL if n == 1 else f"{BASE_URL}/pagina{n}"


# --- Funciones puras (sin red): esto es lo que se testea ---------------------

def anuncios_de_next_data(data: dict) -> list[dict]:
    """De la estructura __NEXT_DATA__ ya parseada -> lista de anuncios crudos."""
    return (
        data.get("props", {})
        .get("pageProps", {})
        .get("fetchResult", {})
        .get("searchFast", {})
        .get("data", [])
    )


def anuncios_de_html(html: str) -> list[dict]:
    """Del HTML de una página de resultados -> lista de anuncios crudos."""
    m = NEXT_DATA_RE.search(html)
    if not m:
        return []
    return anuncios_de_next_data(json.loads(m.group(1)))


def extraer_anuncio(item: dict) -> dict:
    """Un anuncio crudo de FincaRaíz -> solo los 9 campos que nos importan."""
    link = item.get("link") or ""
    barrio = (item.get("locations") or {}).get("location_main") or {}
    return {
        "id": item.get("id"),
        "url": SITIO + link if link else None,
        "titulo": item.get("title"),
        "precio": (item.get("price") or {}).get("amount"),
        "area_m2": item.get("m2"),
        "habitaciones": item.get("bedrooms"),
        "banos": item.get("bathrooms"),
        "barrio": barrio.get("name"),
        "tipo": (item.get("property_type") or {}).get("name"),
        "fecha": item.get("created_at"),
    }


# --- Orquestación (con red) -------------------------------------------------

def ejecutar(paginas: int = 95, salida: str = "data") -> Path:
    """Scrapea `paginas` y deja los CSV en disco. Devuelve la carpeta del día."""
    # Partición por fecha. Un CSV por página (para poder retomar si se corta).
    carpeta = Path(salida) / "fincaraiz" / f"fecha={date.today().isoformat()}"
    carpeta.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        navegador = p.chromium.launch(headless=True)
        pagina = navegador.new_page(user_agent=USER_AGENT)

        for n in range(1, paginas + 1):
            destino = carpeta / f"pagina{n:03d}.csv"
            if destino.exists():
                print(f"[{n:>3}] ya existe, salto")
                continue

            pagina.goto(url_de_pagina(n), wait_until="domcontentloaded", timeout=60_000)
            crudos = anuncios_de_html(pagina.content())
            if not crudos:
                print(f"[{n:>3}] !! sin anuncios (¿sitio cambió? ¿bloqueo?)")
                continue

            filas = [extraer_anuncio(it) for it in crudos]
            with destino.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=CAMPOS)
                w.writeheader()
                w.writerows(filas)
            print(f"[{n:>3}] {len(filas)} anuncios -> {destino.name}")

            time.sleep(DELAY_SEGUNDOS + random.uniform(0, 2))

        navegador.close()

    _combinar(carpeta)
    return carpeta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--paginas", type=int, default=95, help="cuántas páginas bajar")
    ap.add_argument("--salida", default="data", help="carpeta raíz de salida")
    args = ap.parse_args()
    ejecutar(paginas=args.paginas, salida=args.salida)


def _combinar(carpeta: Path) -> None:
    """Junta todos los pagina*.csv en un anuncios.csv, deduplicando por id."""
    vistos: set[str] = set()
    filas: list[dict] = []
    for f in sorted(carpeta.glob("pagina*.csv")):
        with f.open(encoding="utf-8", newline="") as fh:
            for fila in csv.DictReader(fh):
                if fila["id"] in vistos:
                    continue
                vistos.add(fila["id"])
                filas.append(fila)

    salida = carpeta / "anuncios.csv"
    with salida.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CAMPOS)
        w.writeheader()
        w.writerows(filas)

    huecos = {c: sum(1 for x in filas if not x[c]) for c in CAMPOS}
    print(f"\n{len(filas)} anuncios únicos -> {salida}")
    print("Campos con huecos:", {c: n for c, n in huecos.items() if n} or "ninguno")


if __name__ == "__main__":
    main()
