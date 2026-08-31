"""Validación de un anuncios.csv recién scrapeado: la compuerta antes de subir.

Los tests de pytest chequean que el CÓDIGO de extracción no se rompió (contra un
archivo fijo). Esto chequea que los DATOS DE HOY sirven: que llegaron, que no
vinieron vacíos, que no hay basura.
"""

from __future__ import annotations

import csv
from pathlib import Path

CAMPOS_OBLIGATORIOS = ["id", "url", "precio", "barrio", "tipo"]


def validar_csv(ruta: Path, esperado: int) -> list[str]:
    """Devuelve una lista de problemas (vacía = todo bien)."""
    if not ruta.exists():
        return [f"no existe {ruta}"]

    with ruta.open(encoding="utf-8", newline="") as fh:
        filas = list(csv.DictReader(fh))

    problemas: list[str] = []

    # Llegó al menos el 80% de lo esperado (por si el sitio cortó a medias).
    if len(filas) < 0.8 * esperado:
        problemas.append(f"solo {len(filas)} anuncios (esperaba ~{esperado})")

    for campo in CAMPOS_OBLIGATORIOS:
        vacios = sum(1 for f in filas if not f.get(campo))
        if vacios:
            problemas.append(f"{vacios} anuncios sin '{campo}'")

    ids = [f["id"] for f in filas]
    if len(ids) != len(set(ids)):
        problemas.append("hay ids duplicados en anuncios.csv")

    # Precios absurdos: 0, o mal parseados.
    malos = sum(1 for f in filas if not f["precio"].isdigit() or int(f["precio"]) < 1_000_000)
    if malos:
        problemas.append(f"{malos} anuncios con precio sospechoso (<1M o no numérico)")

    return problemas
