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


def quitar_pii(anuncio, campos_pii, campos_texto_libre):
    """Quita los campos del anunciante y oculta teléfonos/correos que
    aparezcan escritos dentro de los campos de texto libre."""
    limpio = {
        campo: valor
        for campo, valor in anuncio.items()
        if campo not in campos_pii
    }
    for campo in campos_texto_libre:
        if isinstance(limpio.get(campo), str):
            limpio[campo] = ocultar_contactos(limpio[campo])
    return limpio
