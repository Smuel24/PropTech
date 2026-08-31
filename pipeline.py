"""Pipeline local, un solo comando:

    scrapear  ->  tests (regresión)  ->  validar datos de hoy  ->  subir a S3

Si cualquier paso falla, NO se sube nada.

Uso:
    python pipeline.py                 # 95 páginas
    python pipeline.py --paginas 5     # prueba
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import pytest

import scrape
from checks import validar_csv
from upload import subir


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--paginas", type=int, default=95)
    args = ap.parse_args()

    carpeta = Path("data/fincaraiz") / f"fecha={date.today().isoformat()}"
    csv_final = carpeta / "anuncios.csv"

    print("=== 1/4  Scrape ===")
    scrape.ejecutar(paginas=args.paginas)

    print("\n=== 2/4  Tests (¿la extracción sigue correcta?) ===")
    if pytest.main(["-q"]) != 0:
        sys.exit("\n✗ Tests fallaron. No se sube nada.")

    print("\n=== 3/4  Validación de los datos de hoy ===")
    problemas = validar_csv(csv_final, esperado=args.paginas * 21)
    if problemas:
        for p in problemas:
            print(f"  - {p}")
        sys.exit("\n✗ Los datos no pasan la validación. No se sube nada.")
    print("  OK")

    print("\n=== 4/4  Subida a S3 ===")
    total = subir()
    print(f"\n✓ Pipeline completo. {total} archivos en S3.")


if __name__ == "__main__":
    main()
