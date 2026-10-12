"""Borrado de datos personales del anunciante (Ley 1581 de 2012)."""

import re

# Celulares colombianos (3xx xxx xxxx, con o sin +57 y separadores). No se
# busca "cualquier número largo" porque borraría precios como 1.125.585.055.
_CELULAR_RE = re.compile(r'(?:\+?57[\s.-]?)?\b3\d{2}[\s.-]?\d{3}[\s.-]?\d{4}\b')
_CORREO_RE = re.compile(r'[\w.+-]+@[\w-]+\.[\w.-]+')

OCULTO = '[oculto]'


def ocultar_contactos(texto):
    texto = _CORREO_RE.sub(OCULTO, texto)
    return _CELULAR_RE.sub(OCULTO, texto)


def _borrar(datos, ruta):
    # Copia cada nivel antes de borrar para no modificar el anuncio original.
    if ruta[0] not in datos:
        return
    if len(ruta) == 1:
        del datos[ruta[0]]
    elif isinstance(datos[ruta[0]], dict):
        datos[ruta[0]] = dict(datos[ruta[0]])
        _borrar(datos[ruta[0]], ruta[1:])


def quitar_pii(anuncio, campos_pii, campos_texto_libre):
    """Quita los campos del anunciante y oculta teléfonos/correos que
    aparezcan escritos dentro de los campos de texto libre. Un campo anidado
    se indica con puntos: `data.mnombrevisitor`."""
    limpio = dict(anuncio)
    for campo in campos_pii:
        _borrar(limpio, campo.split('.'))
    for campo in campos_texto_libre:
        if isinstance(limpio.get(campo), str):
            limpio[campo] = ocultar_contactos(limpio[campo])
    return limpio
