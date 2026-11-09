// Gráfica de líneas en SVG, sin librerías: la CSP del servidor solo deja
// correr scripts propios. Una línea por serie (barrio o tipo), el eje X en
// meses y una línea vertical que sigue al puntero con el valor de cada serie.
;(function () {
  'use strict'

  const SVG = 'http://www.w3.org/2000/svg'
  const ALTO = 280
  const MARGEN = { arriba: 16, derecha: 16, abajo: 32, izquierda: 72 }
  const MESES = [
    'ene',
    'feb',
    'mar',
    'abr',
    'may',
    'jun',
    'jul',
    'ago',
    'sep',
    'oct',
    'nov',
    'dic',
  ]

  function nodo(etiqueta, atributos, padre) {
    const elemento = document.createElementNS(SVG, etiqueta)
    Object.entries(atributos || {}).forEach(([k, v]) =>
      elemento.setAttribute(k, v)
    )
    if (padre) padre.appendChild(elemento)
    return elemento
  }

  // '2026-10-01' -> número de mes continuo, para que un mes sin datos deje
  // su hueco en el eje en vez de juntar los vecinos.
  function indiceMes(fecha) {
    const [anio, mes] = fecha.split('-').map(Number)
    return anio * 12 + (mes - 1)
  }

  function nombreMes(indice) {
    return `${MESES[indice % 12]} ${Math.floor(indice / 12)}`
  }

  // Marcas del eje Y en números redondos (1, 2 o 5 por potencia de 10).
  function marcasRedondas(minimo, maximo, cantidad) {
    if (minimo === maximo) {
      minimo = minimo * 0.9
      maximo = maximo * 1.1 || 1
    }
    const paso0 = (maximo - minimo) / cantidad
    const potencia = Math.pow(10, Math.floor(Math.log10(paso0)))
    const paso =
      [1, 2, 5, 10].map((m) => m * potencia).find((p) => p >= paso0) ||
      10 * potencia
    const desde = Math.floor(minimo / paso) * paso
    const hasta = Math.ceil(maximo / paso) * paso
    const marcas = []
    for (let v = desde; v <= hasta + paso / 2; v += paso) marcas.push(v)
    return marcas
  }

  const tooltip = () => document.getElementById('tooltip')

  function ocultarTooltip() {
    tooltip().hidden = true
  }

  function mostrarTooltip(x, y, titulo, filas) {
    const caja = tooltip()
    caja.replaceChildren()
    const cabeza = document.createElement('div')
    cabeza.className = 'tooltip-titulo'
    cabeza.textContent = titulo
    caja.appendChild(cabeza)
    filas.forEach(({ serie, valor, indice }) => {
      const fila = document.createElement('div')
      fila.className = 'tooltip-fila'
      const muestra = document.createElement('span')
      muestra.className = `muestra serie-${indice}`
      const fuerte = document.createElement('strong')
      fuerte.textContent = valor
      const nombre = document.createElement('span')
      nombre.textContent = ` ${serie}`
      fila.append(muestra, fuerte, nombre)
      caja.appendChild(fila)
    })
    caja.hidden = false
    // Que no se salga de la pantalla por la derecha.
    const ancho = caja.offsetWidth
    const izquierda = Math.min(x + 12, window.innerWidth - ancho - 8)
    caja.style.left = `${Math.max(8, izquierda)}px`
    caja.style.top = `${y + 12}px`
  }

  function leyenda(series) {
    const lista = document.createElement('ul')
    lista.className = 'leyenda'
    series.forEach((serie, i) => {
      const item = document.createElement('li')
      const muestra = document.createElement('span')
      muestra.className = `muestra serie-${serie.color ?? i}`
      item.append(muestra, document.createTextNode(serie.nombre))
      lista.appendChild(item)
    })
    return lista
  }

  /**
   * Dibuja la gráfica dentro de `contenedor`.
   * series: [{ nombre, color (0–4), puntos: [{ mes: 'yyyy-mm-dd', valor }] }]
   * formato: número -> texto (eje Y y tooltip).
   */
  function lineas(contenedor, series, formato, descripcion) {
    contenedor.replaceChildren()
    const conDatos = series.filter((s) => s.puntos.length)
    if (!conDatos.length) {
      const vacio = document.createElement('p')
      vacio.className = 'vacio'
      vacio.textContent = 'Todavía no hay datos mensuales para esta selección.'
      contenedor.appendChild(vacio)
      return
    }
    // Con 2 o más series siempre hay leyenda: el color nunca va solo.
    if (conDatos.length > 1) contenedor.appendChild(leyenda(conDatos))

    const ancho = Math.max(contenedor.clientWidth || 640, 300)
    const internoAncho = ancho - MARGEN.izquierda - MARGEN.derecha
    const internoAlto = ALTO - MARGEN.arriba - MARGEN.abajo

    const meses = [
      ...new Set(
        conDatos.flatMap((s) => s.puntos.map((p) => indiceMes(p.mes)))
      ),
    ].sort((a, b) => a - b)
    const valores = conDatos.flatMap((s) => s.puntos.map((p) => p.valor))
    const marcas = marcasRedondas(Math.min(...valores), Math.max(...valores), 4)
    const yMin = marcas[0]
    const yMax = marcas[marcas.length - 1]
    const mesMin = meses[0]
    const mesMax = meses[meses.length - 1]

    const x = (mes) =>
      MARGEN.izquierda +
      (mesMax === mesMin
        ? internoAncho / 2
        : ((mes - mesMin) / (mesMax - mesMin)) * internoAncho)
    const y = (valor) =>
      MARGEN.arriba +
      internoAlto -
      ((valor - yMin) / (yMax - yMin)) * internoAlto

    const svg = nodo('svg', {
      viewBox: `0 0 ${ancho} ${ALTO}`,
      width: ancho,
      height: ALTO,
      role: 'img',
      'aria-label': descripcion,
      tabindex: '0',
      class: 'svg-grafica',
    })

    // Rejilla y eje Y: tenues, para que resalten los datos.
    marcas.forEach((valor) => {
      nodo(
        'line',
        {
          x1: MARGEN.izquierda,
          x2: ancho - MARGEN.derecha,
          y1: y(valor),
          y2: y(valor),
          class: 'rejilla',
        },
        svg
      )
      const texto = nodo(
        'text',
        {
          x: MARGEN.izquierda - 8,
          y: y(valor),
          class: 'eje',
          'text-anchor': 'end',
          'dominant-baseline': 'middle',
        },
        svg
      )
      texto.textContent = formato(valor)
    })

    // Eje X: a lo sumo ~6 etiquetas para que no se pisen.
    const cada = Math.max(1, Math.ceil(meses.length / 6))
    meses.forEach((mes, i) => {
      if (i % cada !== 0 && i !== meses.length - 1) return
      // Los extremos se alinean hacia adentro para no salirse del dibujo.
      let ancla = 'middle'
      if (meses.length > 1 && i === 0) ancla = 'start'
      if (meses.length > 1 && i === meses.length - 1) ancla = 'end'
      const texto = nodo(
        'text',
        { x: x(mes), y: ALTO - 10, class: 'eje', 'text-anchor': ancla },
        svg
      )
      texto.textContent = nombreMes(mes)
    })

    conDatos.forEach((serie, i) => {
      const color = serie.color ?? i
      const puntos = [...serie.puntos].sort(
        (a, b) => indiceMes(a.mes) - indiceMes(b.mes)
      )
      if (puntos.length > 1) {
        nodo(
          'path',
          {
            d: puntos
              .map(
                (p, j) => `${j ? 'L' : 'M'}${x(indiceMes(p.mes))},${y(p.valor)}`
              )
              .join(' '),
            class: `linea serie-${color}`,
          },
          svg
        )
      }
      // Punto al final (o el único, si hay un solo mes).
      puntos
        .filter((_, j) => puntos.length === 1 || j === puntos.length - 1)
        .forEach((p) =>
          nodo(
            'circle',
            {
              cx: x(indiceMes(p.mes)),
              cy: y(p.valor),
              r: 4,
              class: `punto serie-${color}`,
            },
            svg
          )
        )
    })

    // Capa de interacción: la línea vertical se pega al mes más cercano.
    const guia = nodo(
      'line',
      {
        y1: MARGEN.arriba,
        y2: MARGEN.arriba + internoAlto,
        class: 'guia',
        visibility: 'hidden',
      },
      svg
    )
    const zona = nodo(
      'rect',
      {
        x: MARGEN.izquierda,
        y: MARGEN.arriba,
        width: internoAncho,
        height: internoAlto,
        class: 'zona-hover',
      },
      svg
    )

    let mesActivo = null
    function activar(indice, pantallaX, pantallaY) {
      mesActivo = indice
      const mes = meses[indice]
      guia.setAttribute('x1', x(mes))
      guia.setAttribute('x2', x(mes))
      guia.setAttribute('visibility', 'visible')
      const filas = conDatos
        .map((serie, i) => {
          const punto = serie.puntos.find((p) => indiceMes(p.mes) === mes)
          return punto
            ? {
                serie: serie.nombre,
                valor: formato(punto.valor),
                indice: serie.color ?? i,
              }
            : null
        })
        .filter(Boolean)
      mostrarTooltip(pantallaX, pantallaY, nombreMes(mes), filas)
    }
    function desactivar() {
      guia.setAttribute('visibility', 'hidden')
      ocultarTooltip()
    }
    function masCercano(evento) {
      const caja = svg.getBoundingClientRect()
      const px = ((evento.clientX - caja.left) / caja.width) * ancho
      let mejor = 0
      meses.forEach((mes, i) => {
        if (Math.abs(x(mes) - px) < Math.abs(x(meses[mejor]) - px)) mejor = i
      })
      return mejor
    }
    zona.addEventListener('pointermove', (e) =>
      activar(masCercano(e), e.clientX, e.clientY)
    )
    zona.addEventListener('pointerleave', desactivar)
    // Teclado: flechas para recorrer los meses.
    svg.addEventListener('keydown', (e) => {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
      e.preventDefault()
      const paso = e.key === 'ArrowRight' ? 1 : -1
      const siguiente =
        mesActivo === null
          ? 0
          : Math.min(meses.length - 1, Math.max(0, mesActivo + paso))
      const caja = svg.getBoundingClientRect()
      activar(
        siguiente,
        caja.left + (x(meses[siguiente]) / ancho) * caja.width,
        caja.top + MARGEN.arriba
      )
    })
    svg.addEventListener('blur', desactivar)

    contenedor.appendChild(svg)
  }

  window.Graficas = { lineas }
})()
