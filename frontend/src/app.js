// Lógica de la web: filtros compartidos, 4 vistas (pestañas) y el render de
// cada una. Todo el texto que llega de la API se inserta con textContent,
// nunca como HTML: los títulos vienen de los portales y no son de confianza.
;(function () {
  'use strict'

  const TIPOS = ['apartamento', 'apartaestudio', 'casa', 'casa campestre']
  const PORTALES = {
    fincaraiz: 'FincaRaíz',
    ciencuadras: 'Ciencuadras',
    metrocuadrado: 'Metrocuadrado',
  }
  const MAX_COMPARAR = 5
  // Con menos inmuebles la mediana se mueve mucho: se marca.
  const POCOS_DATOS = 3

  const estado = {
    ciudad: 'Medellín',
    operacion: 'venta',
    tipo: 'apartamento',
    vista: 'precios',
    zonas: [],
    orden: { campo: 'precio_m2_mediana', descendente: true },
    barrioEvolucion: '',
    comparar: [],
    // Color fijo por barrio mientras esté elegido: quitar uno no repinta
    // a los demás.
    colores: {},
    pagina: 1,
    graficas: {},
  }

  // --- Utilidades ------------------------------------------------------------

  const $ = (selector) => document.querySelector(selector)

  function el(etiqueta, propiedades, ...hijos) {
    const elemento = document.createElement(etiqueta)
    Object.entries(propiedades || {}).forEach(([clave, valor]) => {
      if (valor === null || valor === undefined || valor === false) return
      if (clave === 'class') elemento.className = valor
      else if (clave.startsWith('on'))
        elemento.addEventListener(clave.slice(2), valor)
      else elemento.setAttribute(clave, valor === true ? '' : valor)
    })
    hijos.flat().forEach((hijo) => {
      if (hijo === null || hijo === undefined || hijo === false) return
      elemento.append(hijo instanceof Node ? hijo : String(hijo))
    })
    return elemento
  }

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

  function precio(valor) {
    return valor === null || valor === undefined ? '—' : pesos.format(valor)
  }

  // En venta el m² vale millones ("$6,1 M"); en arriendo, miles.
  function precioM2(valor) {
    if (valor === null || valor === undefined) return '—'
    return valor >= 1e6 ? `$${compacto.format(valor)}` : pesos.format(valor)
  }

  function rango(fila) {
    return `${precioM2(fila.precio_m2_p25)} – ${precioM2(fila.precio_m2_p75)}`
  }

  function capitalizar(texto) {
    return texto ? texto.charAt(0).toUpperCase() + texto.slice(1) : ''
  }

  function nombreMes(fecha) {
    const [anio, mes] = fecha.split('-').map(Number)
    return new Date(anio, mes - 1, 1).toLocaleDateString('es-CO', {
      month: 'long',
      year: 'numeric',
    })
  }

  // Solo enlaces http(s): un "javascript:" en los datos no se vuelve link.
  function urlSegura(url, soloHttps) {
    try {
      const parseada = new URL(url)
      const permitidos = soloHttps ? ['https:'] : ['https:', 'http:']
      return permitidos.includes(parseada.protocol) ? parseada.href : null
    } catch {
      return null
    }
  }

  function avisar(mensaje) {
    const aviso = $('#aviso')
    aviso.textContent = mensaje || ''
    aviso.hidden = !mensaje
  }

  async function conCarga(seccion, tarea) {
    seccion.setAttribute('aria-busy', 'true')
    avisar('')
    try {
      await tarea()
    } catch (error) {
      avisar(error.message || 'Algo salió mal consultando los datos.')
    } finally {
      seccion.removeAttribute('aria-busy')
    }
  }

  function filaVacia(tbody, columnas, mensaje) {
    tbody.replaceChildren(
      el('tr', {}, el('td', { colspan: columnas, class: 'vacio' }, mensaje))
    )
  }

  function barriosDisponibles() {
    return [...new Set(estado.zonas.map((z) => z.barrio).filter(Boolean))].sort(
      (a, b) => a.localeCompare(b, 'es')
    )
  }

  // Barrios ordenados por cantidad de inmuebles: los primeros tienen las
  // estadísticas más confiables.
  function barriosConMasDatos() {
    const conteo = {}
    estado.zonas.forEach((z) => {
      if (z.barrio) conteo[z.barrio] = (conteo[z.barrio] || 0) + z.inmuebles
    })
    return Object.keys(conteo).sort((a, b) => conteo[b] - conteo[a])
  }

  function llenarSelect(select, opciones, seleccionado, primera) {
    select.replaceChildren(
      ...(primera ? [el('option', { value: '' }, primera)] : []),
      ...opciones.map((barrio) =>
        el(
          'option',
          { value: barrio, selected: barrio === seleccionado },
          barrio
        )
      )
    )
  }

  function dibujar(clave, contenedor, series, descripcion) {
    estado.graficas[clave] = { contenedor, series, descripcion }
    window.Graficas.lineas(contenedor, series, precioM2, descripcion)
  }

  // --- Vista 1: precio por m² por barrio --------------------------------------

  async function cargarZonas() {
    const { zonas } = await window.Api.precioM2PorZona(estado)
    estado.zonas = zonas
    const barrios = barriosDisponibles()
    llenarSelect($('#barrio-evolucion'), barrios, estado.barrioEvolucion)
    llenarSelect(
      $('#barrio-comparar'),
      barrios.filter((b) => !estado.comparar.includes(b))
    )
    llenarSelect(
      $('#barrio-anuncios'),
      barrios,
      $('#barrio-anuncios').value,
      'Todos'
    )
  }

  function renderPrecios() {
    const tabla = $('#tabla-precios')
    tabla.classList.toggle('sin-tipo', Boolean(estado.tipo))
    const tbody = tabla.querySelector('tbody')
    if (!estado.zonas.length) {
      filaVacia(tbody, 5, 'Todavía no hay anuncios para esta selección.')
      return
    }
    const { campo, descendente } = estado.orden
    const filas = [...estado.zonas].sort((a, b) => {
      const comparacion =
        typeof a[campo] === 'string'
          ? a[campo].localeCompare(b[campo], 'es')
          : a[campo] - b[campo]
      return descendente ? -comparacion : comparacion
    })
    const maximo = Math.max(...filas.map((f) => f.precio_m2_mediana))

    tbody.replaceChildren(
      ...filas.map((fila) => {
        const barra = el('span', { class: 'barra' })
        barra.style.width = `${(fila.precio_m2_mediana / maximo) * 100}%`
        return el(
          'tr',
          {},
          el(
            'th',
            { scope: 'row' },
            el(
              'button',
              {
                type: 'button',
                class: 'enlace',
                onclick: () => {
                  estado.barrioEvolucion = fila.barrio
                  irA('evolucion')
                },
              },
              fila.barrio || 'Sin barrio'
            ),
            fila.sector ? el('span', { class: 'sector' }, fila.sector) : null
          ),
          el('td', { class: 'col-tipo' }, capitalizar(fila.tipo)),
          el(
            'td',
            { class: 'num' },
            entero.format(fila.inmuebles),
            fila.inmuebles < POCOS_DATOS
              ? el(
                  'span',
                  {
                    class: 'etiqueta',
                    title: 'La mediana sale de muy pocos inmuebles',
                  },
                  'pocos datos'
                )
              : null
          ),
          el(
            'td',
            { class: 'col-barra' },
            el(
              'span',
              { class: 'valor-barra' },
              precioM2(fila.precio_m2_mediana)
            ),
            el('span', { class: 'pista', 'aria-hidden': 'true' }, barra)
          ),
          el('td', { class: 'num' }, rango(fila))
        )
      })
    )
    tabla.querySelectorAll('[data-orden]').forEach((boton) => {
      const th = boton.closest('th')
      if (boton.dataset.orden === campo) {
        th.setAttribute('aria-sort', descendente ? 'descending' : 'ascending')
      } else {
        th.removeAttribute('aria-sort')
      }
    })
  }

  // --- Vista 2: evolución de un barrio ----------------------------------------

  async function renderEvolucion() {
    const select = $('#barrio-evolucion')
    const barrio = estado.barrioEvolucion || barriosConMasDatos()[0]
    const tbody = $('#tabla-evolucion tbody')
    $('#tabla-evolucion').classList.toggle('sin-tipo', Boolean(estado.tipo))
    if (!barrio) {
      $('#grafica-evolucion').replaceChildren()
      filaVacia(
        tbody,
        4,
        'Todavía no hay barrios con datos para esta selección.'
      )
      return
    }
    estado.barrioEvolucion = barrio
    select.value = barrio

    const { serie } = await window.Api.evolucion({ ...estado, barrio })
    // Una línea por tipo; el color sigue al tipo, no a su posición.
    const tipos = TIPOS.filter((t) => serie.some((p) => p.tipo === t))
    dibujar(
      'evolucion',
      $('#grafica-evolucion'),
      tipos.map((tipo) => ({
        nombre: capitalizar(tipo),
        color: TIPOS.indexOf(tipo),
        puntos: serie
          .filter((p) => p.tipo === tipo)
          .map((p) => ({ mes: p.mes, valor: p.precio_m2_mediana })),
      })),
      `Mediana mensual del precio por m² en ${barrio}`
    )
    if (!serie.length) {
      filaVacia(tbody, 4, 'Sin datos mensuales todavía.')
      return
    }
    tbody.replaceChildren(
      ...serie.map((punto) =>
        el(
          'tr',
          {},
          el('th', { scope: 'row' }, capitalizar(nombreMes(punto.mes))),
          el('td', { class: 'col-tipo' }, capitalizar(punto.tipo)),
          el('td', { class: 'num' }, entero.format(punto.inmuebles)),
          el('td', { class: 'num' }, precioM2(punto.precio_m2_mediana))
        )
      )
    )
  }

  // --- Vista 3: comparar barrios ----------------------------------------------

  function colorLibre() {
    const usados = Object.values(estado.colores)
    return [0, 1, 2, 3, 4].find((c) => !usados.includes(c))
  }

  function renderChips() {
    $('#barrios-elegidos').replaceChildren(
      ...estado.comparar.map((barrio) =>
        el(
          'li',
          { class: 'chip' },
          el('span', { class: `muestra serie-${estado.colores[barrio]}` }),
          barrio,
          el(
            'button',
            {
              type: 'button',
              'aria-label': `Quitar ${barrio}`,
              onclick: () => {
                estado.comparar = estado.comparar.filter((b) => b !== barrio)
                delete estado.colores[barrio]
                cargarZonas().then(renderComparar, (e) => avisar(e.message))
              },
            },
            '×'
          )
        )
      )
    )
    $('#agregar-barrio').disabled = estado.comparar.length >= MAX_COMPARAR
  }

  function elegirParaComparar(barrio) {
    estado.comparar.push(barrio)
    estado.colores[barrio] = colorLibre()
    llenarSelect(
      $('#barrio-comparar'),
      barriosDisponibles().filter((b) => !estado.comparar.includes(b))
    )
  }

  async function renderComparar() {
    // La primera vez arranca con los 2 barrios que tienen más datos, para
    // que la vista no aparezca vacía.
    if (!estado.comparar.length && !estado.compararIniciado) {
      barriosConMasDatos().slice(0, 2).forEach(elegirParaComparar)
    }
    estado.compararIniciado = true
    renderChips()
    const tbody = $('#tabla-comparar tbody')
    const grafica = $('#grafica-comparar')
    $('#tabla-comparar').classList.toggle('sin-tipo', Boolean(estado.tipo))
    if (estado.comparar.length < 2) {
      filaVacia(tbody, 5, 'Agregue al menos 2 barrios para compararlos.')
      grafica.replaceChildren(
        el('p', { class: 'vacio' }, 'La gráfica aparece con 2 barrios o más.')
      )
      return
    }
    const { barrios } = await window.Api.comparar({
      ...estado,
      barrios: estado.comparar,
    })
    tbody.replaceChildren(
      ...barrios.flatMap(({ barrio, actual }) => {
        const nombre = el(
          'th',
          { scope: 'row' },
          el('span', { class: `muestra serie-${estado.colores[barrio]}` }),
          barrio
        )
        if (!actual.length) {
          return [
            el(
              'tr',
              {},
              nombre,
              el('td', { colspan: 4, class: 'vacio' }, 'Sin anuncios vigentes')
            ),
          ]
        }
        return actual.map((fila) =>
          el(
            'tr',
            {},
            nombre.cloneNode(true),
            el('td', { class: 'col-tipo' }, capitalizar(fila.tipo)),
            el('td', { class: 'num' }, entero.format(fila.inmuebles)),
            el('td', { class: 'num' }, precioM2(fila.precio_m2_mediana)),
            el('td', { class: 'num' }, rango(fila))
          )
        )
      })
    )

    // Con "Todos los tipos" cada barrio tendría varias líneas del mismo
    // color: se pide elegir un tipo.
    if (!estado.tipo) {
      grafica.replaceChildren(
        el(
          'p',
          { class: 'vacio' },
          'Elija un tipo de inmueble para ver la gráfica.'
        )
      )
      return
    }
    dibujar(
      'comparar',
      grafica,
      barrios.map(({ barrio, evolucion }) => ({
        nombre: barrio,
        color: estado.colores[barrio],
        puntos: evolucion.map((p) => ({
          mes: p.mes,
          valor: p.precio_m2_mediana,
        })),
      })),
      `Mediana mensual del precio por m² en ${estado.comparar.join(', ')}`
    )
  }

  // --- Vista 4: buscador de anuncios ------------------------------------------

  // Agrupa por edificio y, dentro, por inmueble: el mismo apartamento en dos
  // portales es una sola tarjeta con dos enlaces.
  function agrupar(anuncios) {
    const grupos = new Map()
    anuncios.forEach((anuncio) => {
      const clave =
        anuncio.edificio_id !== null
          ? `e${anuncio.edificio_id}`
          : `i${anuncio.inmueble_id}`
      if (!grupos.has(clave)) grupos.set(clave, new Map())
      const inmuebles = grupos.get(clave)
      if (!inmuebles.has(anuncio.inmueble_id))
        inmuebles.set(anuncio.inmueble_id, [])
      inmuebles.get(anuncio.inmueble_id).push(anuncio)
    })
    return [...grupos.entries()].map(([clave, inmuebles]) => ({
      edificio: clave.startsWith('e'),
      inmuebles: [...inmuebles.values()],
    }))
  }

  function tarjeta(anuncios) {
    const principal = anuncios[0]
    const imagen = anuncios
      .map((a) => urlSegura(a.imagen_url, true))
      .find(Boolean)
    const detalles = [
      principal.area_m2 ? `${entero.format(principal.area_m2)} m²` : null,
      principal.habitaciones !== null ? `${principal.habitaciones} hab.` : null,
      principal.banos !== null
        ? `${principal.banos} baño${principal.banos === 1 ? '' : 's'}`
        : null,
      principal.garajes
        ? `${principal.garajes} garaje${principal.garajes > 1 ? 's' : ''}`
        : null,
      principal.estrato ? `estrato ${principal.estrato}` : null,
    ].filter(Boolean)

    return el(
      'article',
      { class: 'tarjeta' },
      imagen
        ? el('img', {
            src: imagen,
            alt: '',
            loading: 'lazy',
            referrerpolicy: 'no-referrer',
            class: 'foto',
          })
        : el(
            'div',
            { class: 'foto foto-vacia', 'aria-hidden': 'true' },
            'Sin foto'
          ),
      el(
        'div',
        { class: 'tarjeta-cuerpo' },
        el(
          'h3',
          {},
          principal.titulo ||
            `${capitalizar(principal.tipo)} en ${principal.barrio}`
        ),
        el('p', { class: 'precio' }, precio(principal.precio)),
        el(
          'p',
          { class: 'secundario' },
          `${precioM2(principal.precio_m2)} por m²`,
          principal.administracion
            ? ` · admin. ${precio(principal.administracion)}`
            : ''
        ),
        el('p', { class: 'secundario' }, detalles.join(' · ')),
        el(
          'p',
          { class: 'secundario' },
          [principal.barrio, principal.sector].filter(Boolean).join(', '),
          principal.es_nuevo
            ? el('span', { class: 'etiqueta' }, 'proyecto nuevo')
            : null
        ),
        el(
          'ul',
          { class: 'portales' },
          anuncios.map((anuncio) => {
            const url = urlSegura(anuncio.url)
            const texto = `${PORTALES[anuncio.portal] || anuncio.portal} · ${precio(anuncio.precio)}`
            return el(
              'li',
              {},
              url
                ? el(
                    'a',
                    { href: url, target: '_blank', rel: 'noopener noreferrer' },
                    `Ver en ${texto}`
                  )
                : texto
            )
          })
        )
      )
    )
  }

  async function renderAnuncios() {
    const formulario = new FormData($('#filtros-anuncios'))
    const respuesta = await window.Api.anuncios({
      ciudad: estado.ciudad,
      operacion: estado.operacion,
      tipo: estado.tipo,
      barrio: formulario.get('barrio'),
      precio_min: formulario.get('precio_min'),
      precio_max: formulario.get('precio_max'),
      page: estado.pagina,
    })
    const { anuncios, total, paginas, pagina } = respuesta
    const lista = $('#lista-anuncios')

    $('#resumen-anuncios').textContent = total
      ? `${entero.format(total)} anuncios vigentes, del más barato al más caro.`
      : 'No hay anuncios vigentes con estos filtros.'
    lista.replaceChildren(
      ...agrupar(anuncios)
        .map((grupo) => {
          const tarjetas = grupo.inmuebles.map(tarjeta)
          if (!grupo.edificio || grupo.inmuebles.length < 2) return tarjetas
          return el(
            'section',
            { class: 'grupo-edificio', 'aria-label': 'Mismo edificio' },
            el(
              'h3',
              { class: 'grupo-titulo' },
              `Mismo edificio · ${grupo.inmuebles.length} inmuebles`
            ),
            el('div', { class: 'grupo-tarjetas' }, tarjetas)
          )
        })
        .flat()
    )

    $('#pagina-actual').textContent = paginas
      ? `Página ${pagina} de ${paginas}`
      : ''
    $('#pagina-anterior').disabled = pagina <= 1
    $('#pagina-siguiente').disabled = pagina >= paginas
    $('.paginacion').hidden = paginas <= 1
  }

  // --- Navegación ---------------------------------------------------------------

  const VISTAS = {
    precios: async () => renderPrecios(),
    evolucion: renderEvolucion,
    comparar: renderComparar,
    anuncios: renderAnuncios,
  }

  function irA(vista) {
    if (!VISTAS[vista]) vista = 'precios'
    estado.vista = vista
    if (location.hash !== `#${vista}`)
      history.replaceState(null, '', `#${vista}`)
    document.querySelectorAll('[role="tab"]').forEach((tab) => {
      const activa = tab.dataset.vista === vista
      tab.setAttribute('aria-selected', String(activa))
      tab.tabIndex = activa ? 0 : -1
    })
    document.querySelectorAll('.vista').forEach((seccion) => {
      seccion.hidden = seccion.id !== `vista-${vista}`
    })
    const seccion = $(`#vista-${vista}`)
    conCarga(seccion, VISTAS[vista])
  }

  async function recargar() {
    const seccion = $(`#vista-${estado.vista}`)
    await conCarga(seccion, async () => {
      await cargarZonas()
      await VISTAS[estado.vista]()
    })
  }

  function iniciar() {
    $('#filtros').addEventListener('change', (evento) => {
      const { name, value } = evento.target
      estado[name] = value
      if (name === 'ciudad') {
        // Los barrios son de otra ciudad.
        estado.barrioEvolucion = ''
        estado.comparar = []
        estado.colores = {}
        estado.compararIniciado = false
        $('#barrio-anuncios').value = ''
      }
      estado.pagina = 1
      recargar()
    })

    document.querySelectorAll('[role="tab"]').forEach((tab, i, tabs) => {
      tab.addEventListener('click', () => irA(tab.dataset.vista))
      // Flechas entre pestañas, como pide el patrón de ARIA.
      tab.addEventListener('keydown', (e) => {
        if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
        const siguiente =
          tabs[
            (i + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length
          ]
        siguiente.focus()
        irA(siguiente.dataset.vista)
      })
    })

    $('#tabla-precios thead').addEventListener('click', (evento) => {
      const boton = evento.target.closest('[data-orden]')
      if (!boton) return
      const campo = boton.dataset.orden
      estado.orden = {
        campo,
        descendente:
          estado.orden.campo === campo
            ? !estado.orden.descendente
            : campo !== 'barrio',
      }
      renderPrecios()
    })

    $('#barrio-evolucion').addEventListener('change', (e) => {
      estado.barrioEvolucion = e.target.value
      conCarga($('#vista-evolucion'), renderEvolucion)
    })

    $('#agregar-barrio').addEventListener('click', () => {
      const barrio = $('#barrio-comparar').value
      if (
        !barrio ||
        estado.comparar.includes(barrio) ||
        estado.comparar.length >= MAX_COMPARAR
      )
        return
      elegirParaComparar(barrio)
      conCarga($('#vista-comparar'), renderComparar)
    })

    $('#filtros-anuncios').addEventListener('submit', (e) => {
      e.preventDefault()
      estado.pagina = 1
      conCarga($('#vista-anuncios'), renderAnuncios)
    })
    $('#barrio-anuncios').addEventListener('change', () => {
      estado.pagina = 1
      conCarga($('#vista-anuncios'), renderAnuncios)
    })
    const cambiarPagina = (paso) => {
      estado.pagina += paso
      conCarga($('#vista-anuncios'), renderAnuncios).then(() =>
        $('#resumen-anuncios').scrollIntoView({ block: 'start' })
      )
    }
    $('#pagina-anterior').addEventListener('click', () => cambiarPagina(-1))
    $('#pagina-siguiente').addEventListener('click', () => cambiarPagina(1))

    // Las gráficas se dibujan al ancho real: se rehacen si cambia.
    let espera
    window.addEventListener('resize', () => {
      clearTimeout(espera)
      espera = setTimeout(() => {
        Object.values(estado.graficas).forEach(
          ({ contenedor, series, descripcion }) => {
            if (contenedor.isConnected && contenedor.childNodes.length) {
              window.Graficas.lineas(contenedor, series, precioM2, descripcion)
            }
          }
        )
      }, 150)
    })

    const filtros = $('#filtros')
    filtros.ciudad.value = estado.ciudad
    filtros.operacion.value = estado.operacion
    filtros.tipo.value = estado.tipo

    estado.vista =
      location.hash.slice(1) in VISTAS ? location.hash.slice(1) : 'precios'
    // Primero los barrios (los usan todas las vistas) y luego la vista.
    conCarga($('#vista-precios'), cargarZonas).then(() => irA(estado.vista))
  }

  iniciar()
})()
