// Cliente de la QueryAPI: una función por endpoint. La URL base la inyecta
// publish.sh en config.js (window.APP_CONFIG.apiUrl), desde SSM.
;(function () {
  'use strict'

  class ErrorApi extends Error {
    constructor(mensaje, estado) {
      super(mensaje)
      this.estado = estado
    }
  }

  async function pedir(ruta, parametros) {
    const base = (window.APP_CONFIG && window.APP_CONFIG.apiUrl) || ''
    if (!base) {
      throw new ErrorApi('Falta configurar la URL de la API (config.js).', 0)
    }
    const url = new URL(base.replace(/\/$/, '') + ruta)
    // Los vacíos no se mandan: la API los toma como "sin filtro".
    Object.entries(parametros || {}).forEach(([clave, valor]) => {
      if (valor !== undefined && valor !== null && valor !== '') {
        url.searchParams.set(clave, valor)
      }
    })

    let respuesta
    try {
      respuesta = await fetch(url, { headers: { Accept: 'application/json' } })
    } catch (error) {
      throw new ErrorApi('No se pudo conectar con la API.', 0)
    }
    const cuerpo = await respuesta.json().catch(() => ({}))
    if (!respuesta.ok) {
      // 400: la API explica qué parámetro está mal.
      throw new ErrorApi(
        cuerpo.error || `La API respondió ${respuesta.status}.`,
        respuesta.status
      )
    }
    return cuerpo
  }

  window.Api = {
    ErrorApi,
    precioM2PorZona: ({ ciudad, operacion, tipo }) =>
      pedir('/zonas/precio-m2', { ciudad, operacion, tipo }),
    evolucion: ({ ciudad, barrio, operacion, tipo }) =>
      pedir(`/zonas/${encodeURIComponent(barrio)}/evolucion`, {
        ciudad,
        operacion,
        tipo,
      }),
    comparar: ({ ciudad, barrios, operacion, tipo }) =>
      pedir('/comparar', {
        ciudad,
        barrios: barrios.join(','),
        operacion,
        tipo,
      }),
    anuncios: (filtros) => pedir('/anuncios', filtros),
    historial: (id) => pedir(`/anuncios/${encodeURIComponent(id)}/historial`),
  }
})()
