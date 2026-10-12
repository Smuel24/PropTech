"""Fechas en hora de Colombia (UTC-5 todo el año, sin horario de verano)."""

from datetime import (
    datetime,
    timedelta,
    timezone,
)

ZONA_COLOMBIA = timezone(timedelta(hours=-5))


def ahora_colombia():
    return datetime.now(ZONA_COLOMBIA)
