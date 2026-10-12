"""Registro de portales. Agregar un portal = escribir su adaptador y
registrarlo aquí; las Lambdas no cambian.

Cada adaptador expone:
- PAGINADO: True si el portal se puede recorrer por páginas (`.../pagina2`).
  Si es False, cada búsqueda es una sola página.
- listar_busquedas(descargar) -> lista de búsquedas (dicts serializables).
- nombre_busqueda(busqueda) -> nombre de la carpeta en S3.
- url_pagina(busqueda, pagina) -> URL a descargar.
- total_paginas(html) -> solo si PAGINADO.
- extraer_anuncios(html) -> lista de anuncios crudos. Lanza error si la
  página no tiene la estructura esperada (bloqueo o cambio del sitio).
- quitar_pii(anuncio) -> anuncio sin datos del anunciante.
- mapear_a_esquema_comun(anuncio) -> dict con los campos que espera
  `common/limpieza.limpiar()`. Solo renombra; la limpieza es común.
"""

from src.common.portales import (
    ciencuadras,
    fincaraiz,
    metrocuadrado,
)

PORTALES = {
    'fincaraiz': fincaraiz,
    'ciencuadras': ciencuadras,
    'metrocuadrado': metrocuadrado,
}


def obtener_portal(nombre):
    if nombre not in PORTALES:
        raise ValueError(f'Portal desconocido: {nombre}')
    return PORTALES[nombre]
