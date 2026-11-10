// Landing de oportunidades: compara cada anuncio con la mediana del precio
// por m² de su barrio (vista materializada) para encontrar inmuebles por
// debajo del precio de mercado, y muestra el historial de precio de cada
// inmueble en todos los portales. Todo el texto de los portales se inserta
// con textContent, nunca como HTML.
;(function () {
  'use strict'

  const PORTALES = {
    fincaraiz: 'FincaRaíz',
    ciencuadras: 'Ciencuadras',
    metrocuadrado: 'Metrocuadrado',
  }
  const COLORES = {
    fincaraiz: '#2563eb',
    ciencuadras: '#eb6834',
    metrocuadrado: '#1baf7a',
  }
  const MIN_INMUEBLES = 3 // con menos, la mediana del barrio no es confiable
  const UMBRAL = 0.1 // ±10 % para hablar de barato o caro
  const MAX_PAGINAS = 5 // hasta 500 anuncios por búsqueda
  const SVG = 'http://www.w3.org/2000/svg'

  const $ = (s) => document.querySelector(s)
  let resultados = []

  const pesos = new Intl.NumberFormat('es-CO', {
    style: 'currency',
    currency: 'COP',
    maximumFractionDigits: 0,
  })
  const compacto = new Intl.NumberFormat('es-CO', {
    notation: 'compact',
    maximumFractionDigits: 1,
  })
  const entero = new Intl.NumberFormat('es-CO')
  const millones = (v) => `$${compacto.format(v)}`

  function el(tag, props, ...hijos) {
    const e = document.createElement(tag)
    Object.entries(props || {}).forEach(([k, v]) => {
      if (v === null || v === undefined || v === false) return
      if (k === 'class') e.className = v
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v)
      else e.setAttribute(k, v)
    })
    hijos.flat().forEach((h) => {
      if (h === null || h === undefined || h === false) return
      e.append(h instanceof Node ? h : String(h))
    })
    return e
  }

  function nodoSvg(tag, atributos, padre, texto) {
    const e = document.createElementNS(SVG, tag)
    Object.entries(atributos).forEach(([k, v]) => e.setAttribute(k, v))
    if (texto !== undefined) e.textContent = texto
    padre.appendChild(e)
    return e
  }

  function urlSegura(url) {
    try {
      const u = new URL(url)
      return u.protocol === 'https:' || u.protocol === 'http:' ? u.href : null
    } catch {
      return null
    }
  }

  function filtros() {
    const f = new FormData($('#buscador'))
    return {
      ciudad: f.get('ciudad'),
      operacion: f.get('operacion'),
      tipo: f.get('tipo'),
      precio_max: f.get('precio_max'),
    }
  }

  // --- Cálculo del arbitraje -------------------------------------------------

  function evaluar(anuncio, medianas) {
    const ref = medianas.get(`${anuncio.barrio}|${anuncio.tipo}`)
    if (!ref || ref.inmuebles < MIN_INMUEBLES || !anuncio.precio_m2) {
      return { ...anuncio, descuento: null, ahorro: null, ref: null }
    }
    const descuento = (ref.mediana - anuncio.precio_m2) / ref.mediana
    const ahorro = ref.mediana * anuncio.area_m2 - anuncio.precio
    return { ...anuncio, descuento, ahorro, ref }
  }

  function sinRepetidos(anuncios) {
    // El mismo inmueble en varios portales: se queda el más barato.
    const porInmueble = new Map()
    anuncios.forEach((a) => {
      const previo = porInmueble.get(a.inmueble_id)
      if (!previo || a.precio < previo.precio) porInmueble.set(a.inmueble_id, a)
    })
    return [...porInmueble.values()]
  }

  function ordenar(lista) {
    const criterio = $('#orden').value
    const copia = [...lista]
    if (criterio === 'precio') return copia.sort((a, b) => a.precio - b.precio)
    if (criterio === 'm2')
      return copia.sort((a, b) => a.precio_m2 - b.precio_m2)
    return copia.sort(
      (a, b) => (b.descuento ?? -Infinity) - (a.descuento ?? -Infinity)
    )
  }

  // --- Piezas visuales ---------------------------------------------------------

  function etiqueta(a) {
    if (a.descuento === null) {
      return el('span', { class: 'etiqueta' }, 'Sin referencia del barrio')
    }
    const pct = Math.round(Math.abs(a.descuento) * 100)
    if (a.descuento >= UMBRAL) {
      return el(
        'span',
        { class: 'etiqueta barata' },
        `▼ ${pct} % bajo su barrio`
      )
    }
    if (a.descuento <= -UMBRAL) {
      return el(
        'span',
        { class: 'etiqueta cara' },
        `▲ ${pct} % sobre su barrio`
      )
    }
    return el('span', { class: 'etiqueta' }, 'Precio de mercado')
  }

  function medidor(a) {
    if (!a.ref) return null
    const ratio = a.precio_m2 / a.ref.mediana
    const pos = Math.min(100, Math.max(0, (ratio - 0.5) * 100))
    const punto = el('i', {
      title: `${millones(a.precio_m2)}/m² frente a ${millones(a.ref.mediana)}/m² del barrio`,
    })
    punto.style.left = `${pos}%`
    return el(
      'div',
      {},
      el('div', { class: 'medidor' }, punto),
      el(
        'div',
        { class: 'medidor-texto' },
        el('span', {}, 'Más barato'),
        el('span', {}, `Barrio ${millones(a.ref.mediana)}/m²`),
        el('span', {}, 'Más caro')
      )
    )
  }

  function datos(a) {
    return [
      a.area_m2 ? `${entero.format(Math.round(a.area_m2))} m²` : null,
      a.habitaciones != null ? `${a.habitaciones} hab.` : null,
      a.banos != null ? `${a.banos} baño${a.banos === 1 ? '' : 's'}` : null,
      a.garajes ? `${a.garajes} parq.` : null,
      a.estrato ? `Estrato ${a.estrato}` : null,
    ].filter(Boolean)
  }

  function foto(a, clase) {
    const url = urlSegura(a.imagen_url)
    return url
      ? el('img', {
          src: url,
          alt: '',
          loading: 'lazy',
          referrerpolicy: 'no-referrer',
          class: clase,
        })
      : el('div', { class: 'sin-foto' }, 'Sin foto')
  }

  function tarjeta(a) {
    const t = el(
      'article',
      {
        class: 'tarjeta',
        tabindex: '0',
        'aria-label': `${a.titulo || a.tipo}, ${pesos.format(a.precio)}`,
      },
      el(
        'div',
        { class: 'foto' },
        foto(a),
        etiqueta(a),
        el('span', { class: 'portal' }, PORTALES[a.portal] || a.portal)
      ),
      el(
        'div',
        { class: 'cuerpo' },
        el(
          'div',
          { class: 'fila-precio' },
          el('p', { class: 'precio' }, pesos.format(a.precio)),
          el('span', { class: 'm2' }, `${millones(a.precio_m2)}/m²`)
        ),
        el('h3', {}, a.titulo || `${a.tipo} en ${a.barrio}`),
        el(
          'p',
          { class: 'ubicacion' },
          [a.barrio, a.sector].filter(Boolean).join(', ')
        ),
        el(
          'ul',
          { class: 'chips' },
          datos(a).map((d) => el('li', {}, d))
        ),
        medidor(a),
        a.descuento >= UMBRAL && a.ahorro > 0
          ? el(
              'p',
              { class: 'ahorro' },
              `Potencial: ${millones(a.ahorro)} bajo el valor de su barrio`
            )
          : null
      )
    )
    t.addEventListener('click', () => abrirDetalle(a))
    t.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') abrirDetalle(a)
    })
    return t
  }

  function esqueletos(n) {
    return Array.from({ length: n }, () =>
      el(
        'div',
        { class: 'tarjeta esqueleto', 'aria-hidden': 'true' },
        el('div', { class: 'foto' }),
        el('div', { class: 'linea' }),
        el('div', { class: 'linea' })
      )
    )
  }

  function kpi(valor, texto, clase) {
    return el(
      'div',
      { class: `kpi ${clase || ''}` },
      el('strong', {}, valor),
      el('span', {}, texto)
    )
  }

  // --- Historial de precio -----------------------------------------------------

  function graficaHistorial(puntos, valorBarrio) {
    const ancho = 860,
      alto = 230
    const m = { izq: 70, der: 20, arr: 14, aba: 30 }
    const svg = document.createElementNS(SVG, 'svg')
    svg.setAttribute('viewBox', `0 0 ${ancho} ${alto}`)
    svg.setAttribute('role', 'img')
    svg.setAttribute(
      'aria-label',
      'Historial del precio del inmueble por portal'
    )

    const fechas = [...new Set(puntos.map((p) => p.fecha))].sort()
    const valores = puntos.map((p) => p.precio)
    if (valorBarrio) valores.push(valorBarrio)
    let min = Math.min(...valores),
      max = Math.max(...valores)
    if (min === max) {
      min *= 0.95
      max *= 1.05
    }
    const holgura = (max - min) * 0.12
    min -= holgura
    max += holgura

    const x = (f) =>
      fechas.length === 1
        ? (m.izq + ancho - m.der) / 2
        : m.izq +
          (fechas.indexOf(f) / (fechas.length - 1)) * (ancho - m.izq - m.der)
    const y = (v) =>
      m.arr + (1 - (v - min) / (max - min)) * (alto - m.arr - m.aba)

    ;[min + holgura, (min + max) / 2, max - holgura].forEach((v) => {
      nodoSvg(
        'line',
        { x1: m.izq, x2: ancho - m.der, y1: y(v), y2: y(v), stroke: '#eef0f3' },
        svg
      )
      nodoSvg(
        'text',
        {
          x: m.izq - 10,
          y: y(v) + 4,
          'text-anchor': 'end',
          'font-size': 12,
          fill: '#536072',
        },
        svg,
        millones(v)
      )
    })
    const formatoFecha = (f) =>
      new Date(`${f}T12:00:00`).toLocaleDateString('es-CO', {
        day: 'numeric',
        month: 'short',
      })
    nodoSvg(
      'text',
      {
        x: x(fechas[0]),
        y: alto - 8,
        'font-size': 12,
        fill: '#536072',
        'text-anchor': fechas.length === 1 ? 'middle' : 'start',
      },
      svg,
      formatoFecha(fechas[0])
    )
    if (fechas.length > 1) {
      nodoSvg(
        'text',
        {
          x: x(fechas[fechas.length - 1]),
          y: alto - 8,
          'font-size': 12,
          fill: '#536072',
          'text-anchor': 'end',
        },
        svg,
        formatoFecha(fechas[fechas.length - 1])
      )
    }

    if (valorBarrio) {
      nodoSvg(
        'line',
        {
          x1: m.izq,
          x2: ancho - m.der,
          y1: y(valorBarrio),
          y2: y(valorBarrio),
          stroke: '#8b95a5',
          'stroke-width': 2,
          'stroke-dasharray': '6 5',
        },
        svg
      )
    }

    Object.keys(PORTALES).forEach((portal) => {
      const serie = puntos.filter((p) => p.portal === portal)
      if (!serie.length) return
      if (serie.length > 1) {
        nodoSvg(
          'polyline',
          {
            points: serie.map((p) => `${x(p.fecha)},${y(p.precio)}`).join(' '),
            fill: 'none',
            stroke: COLORES[portal],
            'stroke-width': 2.5,
            'stroke-linejoin': 'round',
          },
          svg
        )
      }
      serie.forEach((p) => {
        const c = nodoSvg(
          'circle',
          {
            cx: x(p.fecha),
            cy: y(p.precio),
            r: 5,
            fill: COLORES[portal],
            stroke: '#fff',
            'stroke-width': 2,
          },
          svg
        )
        nodoSvg(
          'title',
          {},
          c,
          `${PORTALES[portal]} · ${formatoFecha(p.fecha)}: ${pesos.format(p.precio)}`
        )
      })
    })
    return svg
  }

  async function cargarHistorial(a, contenedor) {
    const valorBarrio = a.ref ? a.ref.mediana * a.area_m2 : null
    try {
      const { puntos } = await window.Api.historial(a.id)
      if (!puntos.length) {
        contenedor.replaceChildren(
          el('p', {}, 'Todavía no hay historial para este inmueble.')
        )
        return
      }
      const dias = new Set(puntos.map((p) => p.fecha)).size
      const portales = [...new Set(puntos.map((p) => p.portal))]
      contenedor.replaceChildren(
        el(
          'p',
          {},
          `${dias} día${dias === 1 ? '' : 's'} de seguimiento en ${portales.length} portal${portales.length === 1 ? '' : 'es'}. Pase el mouse por los puntos para ver cada precio.`
        ),
        el(
          'div',
          { class: 'leyenda' },
          portales.map((p) => {
            const s = el('span', {}, PORTALES[p] || p)
            s.style.setProperty('--c', COLORES[p])
            return s
          }),
          valorBarrio
            ? el(
                'span',
                { class: 'ref' },
                `Valor según su barrio (${millones(valorBarrio)})`
              )
            : null
        ),
        el(
          'div',
          { class: 'grafica-historial' },
          graficaHistorial(puntos, valorBarrio)
        )
      )
    } catch (error) {
      contenedor.replaceChildren(
        el('p', {}, error.message || 'No se pudo cargar el historial.')
      )
    }
  }

  function abrirDetalle(a) {
    const dialogo = $('#detalle')
    const url = urlSegura(a.url)
    const historial = el(
      'div',
      {},
      el('p', {}, 'Cargando historial de precio…')
    )
    dialogo.replaceChildren(
      el(
        'button',
        {
          class: 'cerrar',
          'aria-label': 'Cerrar',
          onclick: () => dialogo.close(),
        },
        '×'
      ),
      el(
        'div',
        { class: 'detalle' },
        el('div', { class: 'foto-grande' }, foto(a)),
        el(
          'div',
          { class: 'info' },
          etiqueta(a),
          el('h2', {}, a.titulo || `${a.tipo} en ${a.barrio}`),
          el(
            'p',
            { class: 'ubicacion' },
            [a.barrio, a.sector].filter(Boolean).join(', ')
          ),
          el('p', { class: 'precio' }, pesos.format(a.precio)),
          el(
            'p',
            { class: 'm2' },
            `${millones(a.precio_m2)}/m²`,
            a.administracion
              ? ` · administración ${pesos.format(a.administracion)}`
              : ''
          ),
          el(
            'ul',
            { class: 'chips' },
            datos(a).map((d) => el('li', {}, d))
          ),
          medidor(a),
          a.descuento >= UMBRAL && a.ahorro > 0
            ? el(
                'p',
                { class: 'ahorro' },
                `Potencial: ${millones(a.ahorro)} bajo el valor de su barrio`
              )
            : null,
          el(
            'div',
            { class: 'portales-lista' },
            url
              ? el(
                  'a',
                  {
                    class: 'boton',
                    href: url,
                    target: '_blank',
                    rel: 'noopener noreferrer',
                  },
                  `Ver en ${PORTALES[a.portal] || a.portal}`
                )
              : null
          )
        ),
        el(
          'section',
          { class: 'seccion-historial' },
          el('h3', {}, 'Historial de precio'),
          historial
        )
      )
    )
    dialogo.showModal()
    cargarHistorial(a, historial)
  }

  // --- Búsqueda ----------------------------------------------------------------

  function render() {
    $('#grid').replaceChildren(...ordenar(resultados).map(tarjeta))
    const f = filtros()
    $('#titulo-resultados').textContent =
      `${f.operacion === 'venta' ? 'En venta' : 'En arriendo'} en ${f.ciudad}`
  }

  async function buscar(evento) {
    if (evento) evento.preventDefault()
    const f = filtros()
    $('#estado').textContent = ''
    $('#grid').replaceChildren(...esqueletos(8))
    try {
      const [{ zonas }, primera] = await Promise.all([
        window.Api.precioM2PorZona(f),
        window.Api.anuncios({ ...f, page: 1 }),
      ])
      const medianas = new Map(
        zonas.map((z) => [
          `${z.barrio}|${z.tipo}`,
          { mediana: z.precio_m2_mediana, inmuebles: z.inmuebles },
        ])
      )
      const resto = await Promise.all(
        Array.from(
          { length: Math.max(0, Math.min(primera.paginas, MAX_PAGINAS) - 1) },
          (_, i) => window.Api.anuncios({ ...f, page: i + 2 })
        )
      )
      const anuncios = [primera, ...resto].flatMap((r) => r.anuncios)
      resultados = sinRepetidos(anuncios).map((a) => evaluar(a, medianas))

      const oportunidades = resultados.filter(
        (a) => a.descuento >= UMBRAL
      ).length
      const barrios = new Set(zonas.map((z) => z.barrio)).size
      $('#kpis').replaceChildren(
        kpi(
          entero.format(oportunidades),
          `oportunidades ≥ ${UMBRAL * 100} % bajo su barrio`,
          'destacado'
        ),
        kpi(entero.format(primera.total), 'anuncios vigentes analizados'),
        kpi(entero.format(barrios), 'barrios con precio de referencia'),
        kpi('3', 'portales comparados')
      )
      $('#estado').textContent = resultados.length
        ? ''
        : 'No hay anuncios con estos filtros. Pruebe otra ciudad o un presupuesto mayor.'
      render()
    } catch (error) {
      $('#grid').replaceChildren()
      $('#estado').textContent = error.message || 'No se pudo consultar la API.'
    }
  }

  document.body.appendChild(el('dialog', { id: 'detalle' }))
  $('#detalle').addEventListener('click', (e) => {
    if (e.target.id === 'detalle') e.target.close() // clic fuera de la ventana
  })
  $('#buscador').addEventListener('submit', buscar)
  $('#orden').addEventListener('change', render)
  buscar()
})()
