"""Dimensiones de calidad de datos y DQS (Data Quality Score).

Solo cálculos, sin AWS: el handler lee la plata y RDS y le pasa los datos.
Cada dimensión va de 0 a 100. Si no hay datos para una dimensión (por
ejemplo, RDS vacío ese día) vale None y el DQS se calcula con las demás.
"""

import statistics
from collections import Counter

# Campos opcionales del anuncio limpio: los obligatorios (precio, área,
# tipo, ciudad...) ya los garantiza ValidateAndClean y siempre darían 100 %.
CAMPOS_COMPLETITUD = (
    'barrio',
    'estrato',
    'habitaciones',
    'banos',
    'garajes',
    'coordenadas_exactas',
    'direccion',
    'titulo',
    'imagen_url',
    'administracion',
    'publicado_en',
)

# Un precio/m² más allá de 3 rangos intercuartiles se considera atípico.
FACTOR_IQR = 3


def _porcentaje(parte, total):
    return round(100 * parte / total, 1) if total else None


def _tiene(registro, campo):
    if campo == 'coordenadas_exactas':
        return (registro.get('latitud') is not None and
                not registro.get('coordenadas_aproximadas'))
    return registro.get(campo) not in (None, '')


def completitud_por_campo(limpios):
    return {
        campo: _porcentaje(sum(_tiene(r, campo) for r in limpios), len(limpios))
        for campo in CAMPOS_COMPLETITUD
    }


def completitud(limpios):
    por_campo = completitud_por_campo(limpios)
    if not limpios:
        return None
    return round(statistics.fmean(por_campo.values()), 1)


def validez(cantidad_limpios, cantidad_rechazados):
    return _porcentaje(cantidad_limpios, cantidad_limpios + cantidad_rechazados)


def motivos_de_rechazo(rechazados):
    return dict(Counter(m for r in rechazados for m in r['motivos']))


def _limites_iqr(valores):
    # "inclusive" (como Excel y pandas): con el método por defecto, en
    # muestras pequeñas el propio atípico estira el cuartil 3 y se esconde.
    q1, _, q3 = statistics.quantiles(valores, n=4, method='inclusive')
    rango = q3 - q1
    return q1 - FACTOR_IQR * rango, q3 + FACTOR_IQR * rango


def exactitud(limpios):
    # Atípicos por operación: el m² de arriendo y el de venta están en
    # escalas distintas (miles vs. millones).
    plausibles = total = 0
    for operacion in {r['operacion']
                      for r in limpios}:
        valores = [
            r['precio_m2'] for r in limpios if r['operacion'] == operacion
        ]
        total += len(valores)
        if len(valores) < 4:
            # Con tan pocos datos no hay cuartiles: no se marca nada.
            plausibles += len(valores)
            continue
        minimo, maximo = _limites_iqr(valores)
        plausibles += sum(minimo <= v <= maximo for v in valores)
    return _porcentaje(plausibles, total)


def unicidad(anuncios, inmuebles):
    # Inmuebles distintos sobre anuncios: 100 = ningún anuncio repetido
    # entre portales. Mide la duplicación de la fuente; el oro ya está
    # deduplicado.
    return _porcentaje(inmuebles, anuncios)


def consistencia(edificios_consistentes, edificios_con_varios):
    return _porcentaje(edificios_consistentes, edificios_con_varios)


def dqs(dimensiones, pesos):
    # Promedio ponderado de las dimensiones con datos; los pesos de las que
    # faltan se reparten entre las demás.
    disponibles = {
        d: v
        for d, v in dimensiones.items()
        if v is not None
    }
    peso_total = sum(pesos[d] for d in disponibles)
    if not peso_total:
        return None
    return round(
        sum(v * pesos[d] for d, v in disponibles.items()) / peso_total, 1)
