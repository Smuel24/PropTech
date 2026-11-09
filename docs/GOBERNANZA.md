# Gobernanza de datos

Este documento describe qué datos maneja PropTech, dónde viven, de dónde sale cada campo, quién responde por cada actividad y qué reglas de calidad se aplican hoy. Complementa a [`ARQUITECTURA.md`](ARQUITECTURA.md), que explica el porqué del diseño.

La fuente de verdad es el código. Si este documento y el código no coinciden, manda el código y hay que corregir este documento. Cada sección dice en qué archivos se basa.

- [1. Principios](#1-principios)
- [2. Catálogo de datos](#2-catálogo-de-datos)
- [3. Diccionario de datos](#3-diccionario-de-datos)
- [4. Linaje](#4-linaje)
- [5. Matriz RACI](#5-matriz-raci)
- [6. Reglas de calidad implementadas](#6-reglas-de-calidad-implementadas)
- [7. Privacidad y control de acceso](#7-privacidad-y-control-de-acceso)
- [8. Métricas de calidad](#8-métricas-de-calidad)

---

## 1. Principios

1. **Datos personales fuera desde el primer paso.** La PII del anunciante se borra en PageScraper, antes de escribir nada en S3. Ninguna capa guarda nombres, teléfonos ni correos (Ley 1581 de 2012).
2. **Nada se pierde en silencio.** Un anuncio inválido va a `rejected/` con sus motivos. Una página o un batch que falla termina en una DLQ, y la DLQ dispara una alarma por correo (stack `alerts`). ListingsFinder no tiene DLQ, así que su alarma mira la métrica `Errors`.
3. **Todo se puede reprocesar.** Las llaves de S3 son determinísticas y la carga a RDS es un upsert, así que correr dos veces el mismo día no duplica nada.
4. **Ante la duda, no fusionar.** La deduplicación solo une dos anuncios cuando es casi seguro que son el mismo inmueble. Un duplicado sobrante desvía un poco la estadística; una fusión equivocada esconde un apartamento.
5. **Mínimo privilegio.** Cada Lambda tiene su propio rol y la API lee con un usuario de solo lectura.

---

## 2. Catálogo de datos

Basado en `infrastructure/serverless/{storage,queue,rds}` y en las migraciones de `backend/database/rds/versions/`.

### 2.1 Conjuntos de datos

| Conjunto | Capa | Dónde vive | Formato | Lo escribe | Lo lee | Frecuencia | Retención | PII |
|---|---|---|---|---|---|---|---|---|
| Páginas crudas | Bronce | `s3://<bucket>/raw/<portal>/<fecha>/<busqueda>/pagina-NNN.json` | JSON, una página de resultados | PageScraper | ValidateAndClean | Diaria por portal | Indefinida; versiones viejas 30 días | No, se quita antes de escribir |
| Anuncios limpios | Plata | `s3://<bucket>/clean/<misma ruta>` | JSON `{fuente, anuncios[]}` | ValidateAndClean | DedupeAndPersist | Diaria | Indefinida; versiones viejas 30 días | No |
| Anuncios rechazados | Plata (cuarentena) | `s3://<bucket>/rejected/<misma ruta>` | JSON `{fuente, rechazados[{motivos, anuncio}]}` | ValidateAndClean | Equipo (revisión manual) | Diaria | Indefinida; versiones viejas 30 días | No |
| Resultados de perfilamiento | Transversal | `s3://<bucket>/profiling/<fecha>.json` | JSON, un informe por día (DQS, 5 dimensiones, por portal, motivos de rechazo) | ProfileData | Equipo; las métricas van a CloudWatch (`PropTech/Calidad`) | Diaria, 7 a. m. Colombia | Indefinida | No, solo conteos y porcentajes |
| Modelo analítico | Oro | RDS PostgreSQL, base `proptech`, esquema `public` | Tablas (estrella + JSONB) | DedupeAndPersist | QueryAPI (`/anuncios`) y ProfileData (unicidad y consistencia) | Diaria, 6 a. m. Colombia | Mientras exista la instancia | No |
| Vistas de mercado | Oro | `mv_precio_m2_zona`, `mv_evolucion_mensual` | Vistas materializadas | `REFRESH` al final de DedupeAndPersist | QueryAPI (`/zonas/precio-m2`, `/evolucion`, `/comparar`), que alimenta la web | Diaria | Se recalculan en cada carga | No |

El bucket tiene versionado, cifrado AES256 y todo el acceso público bloqueado. La instancia de RDS tiene `StorageEncrypted: true`.

### 2.2 Datos en tránsito y colas

| Cola | Contenido | Retención | Qué significa un mensaje ahí |
|---|---|---|---|
| `pages-to-scrape` | `{portal, busqueda, pagina, fecha}`, una página por mensaje | 4 días (valor por defecto de SQS) | Trabajo pendiente de PageScraper |
| `pages-to-scrape-dlq` | El mismo mensaje, tras 3 intentos fallidos | 14 días | Página bloqueada o con un formato que el sitio cambió |
| `validate-and-clean-dlq` | El evento S3 que falló (destino `onFailure`) | 14 días | No se pudo leer o escribir una página de bronce |
| `dedupe-and-persist-dlq` | El evento del batch que falló (destino `onFailure`) | 14 días | Uno o más anuncios del día no llegaron a RDS |

Una DLQ con mensajes es un incidente de calidad, no solo de operación: son datos del día que faltan en el oro.

### 2.3 Credenciales

También hacen parte del catálogo, porque deciden quién puede leer qué.

| Secreto (Secrets Manager) | Usuario | Lo usa | Permisos |
|---|---|---|---|
| `/proptech-rds/MasterCredentials` | `proptech_admin` | DedupeAndPersist, migraciones de Alembic | Dueño del esquema |
| `/proptech-rds/ReadOnlyCredentials` | `proptech_lectura` | QueryAPI y ProfileData | `SELECT` sobre `public`, incluidas las tablas futuras (`ALTER DEFAULT PRIVILEGES`) |

Los nombres y ARN se publican en SSM para que los otros stacks los resuelvan sin copiarlos.

---

## 3. Diccionario de datos

### 3.1 Bronce: página cruda (`raw/`)

Basado en `backend/src/page_scraper/handler.py`.

| Campo | Tipo | Significado |
|---|---|---|
| `portal` | texto: `fincaraiz`, `ciencuadras`, `metrocuadrado` | Portal de origen |
| `url` | texto | URL exacta que se descargó |
| `busqueda` | objeto `{operacion, tipo, ciudad, ...}` | La búsqueda que produjo la página. Su `operacion` decide qué precio se usa más adelante |
| `pagina` | entero ≥ 1 | Número de página dentro de la búsqueda |
| `scraped_at` | fecha y hora ISO 8601, hora Colombia | Momento de la descarga |
| `anuncios` | lista de objetos | Los anuncios tal como los trae el portal, **ya sin PII**. Cada portal tiene su propio formato |

### 3.2 Plata: anuncio limpio (`clean/`)

Esquema común, igual para los 3 portales. Lo produce `limpiar()` en `backend/src/common/limpieza.py` a partir de lo que entrega `mapear_a_esquema_comun()` de cada portal. La columna **Origen** dice de qué campo del portal sale cada uno (FincaRaíz / Ciencuadras / Metrocuadrado).

| Campo | Tipo y dominio | Significado | Origen | Regla |
|---|---|---|---|---|
| `portal` | texto | Portal de origen | Página de bronce | — |
| `fecha` | `yyyy-mm-dd` | Día de la corrida (hora Colombia) | Ruta S3 del bronce | Fijada por ListingsFinder |
| `scraped_at` | ISO 8601 | Momento de la descarga | Página de bronce | — |
| `fuente_s3_key` | texto | Llave del objeto de bronce de donde salió | Evento S3 | Linaje del registro |
| `listing_id` | texto, obligatorio | Id del anuncio en el portal | `id` / `id` / `midinmueble` | Rechaza `sin_id` |
| `url_anuncio` | texto | Enlace al anuncio | `link` / `url` / `link`, con el dominio del portal | — |
| `imagen_url` | texto o nulo | Foto principal | `img` / siempre nulo (anti-hotlink) / `imageLink` | — |
| `titulo` | texto o nulo | Título del anuncio, con teléfonos y correos ocultos | `title` / no tiene / `title` | Oculto con `[oculto]` |
| `operacion` | `venta` o `arriendo` | Operación del registro | `busqueda.operacion` | Rechaza `operacion_no_coincide` si el anuncio no la ofrece |
| `tipo_inmueble` | `apartamento`, `apartaestudio`, `casa`, `casa campestre` | Tipo normalizado | `property_type.name` / `realEstateType` / `mtipoinmueble.nombre` | Rechaza `tipo_fuera_de_catalogo` |
| `precio` | entero, COP | Precio de venta, o canon mensual en arriendo | Precio de la operación de la búsqueda: `price.amount` / `salePrice` o `rentPrice` / `mvalorventa` o `mvalorarriendo` | Rechaza `precio_invalido` |
| `administracion` | entero COP o nulo | Cuota de administración mensual | `commonExpenses.amount` / `adminValue` / `data.mvaloradministracion` | Fuera de 1–10⁹ → nulo |
| `area_m2` | decimal, 10–10.000 | Área en m² | `m2` o `m2Built` / `area` o `privateArea` / `marea` o `areaprivada` | Rechaza `area_invalida` |
| `precio_m2` | entero, COP/m² | `round(precio / area_m2)` | Calculado | Rechaza `precio_m2_fuera_de_rango` |
| `habitaciones` | entero 0–20 o nulo | Habitaciones | `bedrooms` / `rooms` / `mnrocuartos` | Fuera de rango → nulo |
| `banos` | entero 0–20 o nulo | Baños | `bathrooms` / `baths` / `mnrobanos` | Fuera de rango → nulo |
| `garajes` | entero 0–20 o nulo | Parqueaderos | `garage` / `garages` / `mnrogarajes` | Fuera de rango → nulo |
| `estrato` | entero 1–6 o nulo | Estrato socioeconómico | `stratum` / `stratum` / `estrato` | Fuera de rango → nulo |
| `ciudad` | `Medellín`, `Envigado`, `Itagüí`, `Sabaneta`, `Bello` | Municipio | `locations.city` / `city` / `mciudad.nombre` | Rechaza `ciudad_fuera_de_alcance` |
| `barrio` | texto o nulo, en mayúscula inicial y sin tildes | Barrio | `locations.location_main` o `neighbourhood` / `neighborhood` / `mbarrio` | Valores basura y el nombre de la ciudad → nulo |
| `sector` | texto o nulo | Zona o comuna | `locations.zone` o `commune` / `locality` / `mzona.nombre` | Igual que barrio |
| `latitud`, `longitud` | decimal o nulo | Coordenadas | `latitude`, `longitude` / `coordinates.*` / `localizacion.lat`, `lon` | Fuera de la caja del Valle de Aburrá → nulo |
| `coordenadas_aproximadas` | booleano o nulo | El portal muestra un punto aproximado, no la dirección real | `not showAddress` / siempre `false` / `ubicacionaproximada == 'S'` | Nulo si no hay coordenadas |
| `direccion` | texto o nulo | Dirección tal como la escribe el portal | `address` / `address` / no la trae | — |
| `direccion_normalizada` | texto o nulo | Dirección en minúsculas, sin tildes y con abreviaturas unificadas (`cra` → `carrera`, `no` → `#`) | Calculado | — |
| `es_nuevo` | booleano o nulo | Proyecto nuevo (sobre planos o para estrenar) | `isProject` / no la trae / `mestadoinmueble == 'Nuevo'` | Nunca se fusiona en la deduplicación |
| `publicado_en` | fecha o nulo | Fecha de publicación según el portal | `created_at` / `createdAt` / no la trae | Se toman los primeros 10 caracteres si tienen forma de fecha |
| `payload` | objeto | El anuncio crudo (sin PII) | Bronce | Se guarda en `anuncios_raw.payload` |

Un rechazado en `rejected/` guarda `motivos` (lista de los códigos de la sección 6.2) y el `anuncio` crudo, para revisarlo sin volver al portal.

### 3.3 Oro: RDS PostgreSQL (`proptech`, esquema `public`)

Basado en `backend/database/rds/versions/0001_esquema.py` y `0003_vistas_mercado.py`.

**Dimensiones**

| Tabla | Columnas | Notas |
|---|---|---|
| `dim_tipo_inmueble` | `id`, `nombre` (único) | Catálogo cerrado de 4 tipos, cargado por la migración. Es el mismo de `limpieza.py` |
| `dim_ubicacion` | `id`, `ciudad`, `barrio` (`''` si no hay), `sector` (`''` si no hay) | Único por `(ciudad, barrio)`. Se crea la primera vez que aparece el barrio. El barrio vacío es `''` y no `NULL` porque `NULL` no cuenta para el `UNIQUE` |
| `dim_tiempo` | `id` (`yyyymmdd`), `fecha`, `dia`, `mes`, `trimestre`, `anio`, `dia_semana` (ISO, 1 = lunes) | Precargada de 2026 a 2030 |

**Entidades**

| Tabla | Columnas | Notas |
|---|---|---|
| `edificios` | `id`, `latitud`, `longitud`, `ubicacion_id`, `direccion`, `creado_en` | Agrupa los anuncios con coordenadas exactas que están a menos de 30 m del mismo punto. La web muestra el grupo completo |
| `inmuebles` | `id`, `edificio_id` (opcional), `tipo_inmueble_id`, `operacion`, `ubicacion_id`, `area_m2`, `habitaciones`, `banos`, `es_nuevo`, `creado_en` | El inmueble físico. Uno o varios anuncios (de portales distintos) apuntan a él. **Es la unidad que cuentan las estadísticas** |
| `anuncios_raw` | Todos los campos de la plata más `inmueble_id`, `first_seen`, `last_seen` y `payload` (JSONB) | Último estado conocido de cada anuncio. Único por `(portal, listing_id, operacion)`. `first_seen` y `last_seen` dicen cuándo se vio por primera y última vez |

**Hecho**

| Tabla | Grano | Columnas | Notas |
|---|---|---|---|
| `hecho_publicaciones` | Un anuncio en un día | `anuncio_id`, `fecha_id`, `inmueble_id`, `ubicacion_id`, `tipo_inmueble_id`, `operacion`, `portal`, `precio`, `area_m2`, `precio_m2` | Llave `(anuncio_id, fecha_id)`. Las dimensiones se copian para que la API no tenga que unir con `anuncios_raw`. Es la base de la evolución en el tiempo |

**Vistas materializadas**

| Vista | Qué responde | Columnas | Regla de negocio |
|---|---|---|---|
| `mv_precio_m2_zona` | Precio/m² actual por barrio (`/zonas/precio-m2`, `/comparar`) | `ubicacion_id`, `ciudad`, `barrio`, `sector`, `operacion`, `tipo_inmueble_id`, `tipo`, `inmuebles`, `precio_m2_promedio`, `precio_m2_mediana`, `precio_m2_p25`, `precio_m2_p75` | Oferta vigente: anuncios vistos en los 30 días anteriores al último día cargado. Un precio por inmueble (el del anuncio visto más recientemente) |
| `mv_evolucion_mensual` | Serie mensual por barrio (`/zonas/{barrio}/evolucion`) | `ubicacion_id`, `ciudad`, `barrio`, `operacion`, `tipo_inmueble_id`, `tipo`, `mes`, `inmuebles`, `precio_m2_promedio`, `precio_m2_mediana` | Un valor por inmueble y mes: un anuncio visto 30 días no pesa 30 veces más que uno visto un solo día |

Ninguna tabla tiene columnas de PII. `payload` guarda el anuncio crudo ya limpio de PII desde el bronce.

---

## 4. Linaje

### 4.1 Recorrido de un anuncio

```mermaid
flowchart LR
    P[Portal<br/>FincaRaíz / Ciencuadras / Metrocuadrado]
    LF[ListingsFinder]
    Q[(SQS<br/>pages-to-scrape)]
    PS[PageScraper<br/>quita PII]
    B[(S3 raw/<br/>BRONCE)]
    VC[ValidateAndClean]
    C[(S3 clean/<br/>PLATA)]
    R[(S3 rejected/)]
    DP[DedupeAndPersist<br/>batch 6 a. m.]
    O[(RDS<br/>ORO)]
    MV[(Vistas<br/>materializadas)]
    API[QueryAPI<br/>solo lectura]
    W[Web]

    P -- búsquedas --> LF --> Q --> PS
    P -- HTML --> PS --> B --> VC
    VC --> C --> DP --> O --> MV --> API --> W
    VC --> R
    Q -. 3 fallos .-> DLQ1[(pages-to-scrape-dlq)]
    VC -. fallo .-> DLQ2[(validate-and-clean-dlq)]
    DP -. fallo .-> DLQ3[(dedupe-and-persist-dlq)]
```

1. **EventBridge** dispara ListingsFinder una vez al día por portal (07:00, 08:00 y 09:00 UTC). ListingsFinder fija la `fecha` de la corrida y encola un mensaje por página de resultados.
2. **PageScraper** baja la página, extrae los anuncios del JSON embebido, **borra la PII** y guarda el bronce con una llave determinística.
3. **ValidateAndClean** se dispara con cada objeto nuevo en `raw/`. Traduce cada anuncio al esquema común, lo limpia y lo escribe en `clean/` o en `rejected/` con la misma ruta.
4. **DedupeAndPersist** corre a las 6 a. m. (hora Colombia), lee todo `clean/<portal>/<fecha>/`, agrupa en edificios, deduplica en inmuebles, hace el upsert en `anuncios_raw`, agrega el snapshot del día en `hecho_publicaciones` y refresca las vistas.
5. **QueryAPI** lee las vistas y las tablas con `proptech_lectura`, y la web muestra el resultado.

### 4.2 Trazabilidad hacia atrás

Desde cualquier cifra de la web se puede llegar hasta la página original:

| Desde | Hacia | Cómo |
|---|---|---|
| Vista de mercado | Inmuebles | `ubicacion_id`, `operacion` y `tipo_inmueble_id` → `inmuebles` y `anuncios_raw` vigentes |
| Inmueble | Anuncios de cada portal | `anuncios_raw.inmueble_id` |
| Anuncio en RDS | Crudo del portal | `anuncios_raw.payload` (JSONB) |
| Anuncio limpio | Objeto de bronce | `fuente_s3_key` en la plata. `clean/` y `rejected/` repiten la ruta de `raw/` |
| Objeto de bronce | URL del portal | `url`, `busqueda` y `pagina` dentro del JSON |

### 4.3 Linaje de los campos calculados

| Campo | Se calcula en | A partir de |
|---|---|---|
| `operacion` | `limpieza.limpiar` | La búsqueda (no el anuncio), porque un anuncio "Venta y Arriendo" sale en las dos |
| `precio` | `limpieza.limpiar` | `precio_venta` o `precio_arriendo` según la operación |
| `precio_m2` | `limpieza.limpiar` | `round(precio / area_m2)` |
| `barrio`, `sector` | `limpieza._barrio` | Texto del portal sin tildes ni signos, con valores basura vaciados |
| `direccion_normalizada` | `limpieza.normalizar_direccion` | `direccion` |
| `edificio_id` | `persistencia._edificio` | `latitud`, `longitud` exactas (menos de 30 m, distancia haversine) |
| `inmueble_id` | `persistencia._buscar_inmueble` | Edificio, portal, operación, tipo, habitaciones, baños, área y precio (ver 6.3) |
| `first_seen`, `last_seen` | `persistencia._guardar_anuncio` | `LEAST` y `GREATEST` de la `fecha` de cada corrida |
| `fecha_id` | `persistencia.fecha_id` | `fecha` en formato `yyyymmdd` |
| `precio_m2_mediana`, `p25`, `p75` | Migración `0003` | `percentile_cont` sobre un precio por inmueble |

El diagrama completo de la arquitectura está en [`ARQUITECTURA.md`](ARQUITECTURA.md).

---

## 5. Matriz RACI

### Roles

- **Arquitecto de Datos / Pipelines** (Samuel Molina Echeverri): diseña, construye y despliega la infraestructura, las Lambdas y el modelo de datos. Responde por la construcción, no por la operación ni por la gobernanza.
- **Gobernanza y Calidad de Datos / DataOps** (David Felipe Rios): define las reglas de calidad y de privacidad, aprueba los cambios que las afectan, opera el pipeline (DLQ, reprocesos, costos), hace el perfilamiento y mantiene este documento.
- **Docente** (`jurest82`): revisa las entregas y fija las reglas del curso.
- **Usuario de la web**: comprador o arrendatario que consulta las estadísticas.

Los portales son la fuente de los datos, pero no participan en el proceso. Por eso no aparecen en la matriz: el equipo responde por respetar su `robots.txt`, sus términos y los límites de peticiones.

| Actividad | Arquitecto de Datos | Gobernanza y Calidad | Docente | Usuario |
|---|---|---|---|---|
| Elegir portales y revisar `robots.txt` y términos de uso | C | R, A | I | |
| Construir y mantener los adaptadores de cada portal | R, A | C | | |
| Definir qué campos son PII y cómo se borran | C | R, A | I | |
| Implementar el borrado de PII (`pii.py`) | R | A | | |
| Definir las reglas de validación, rangos y catálogos | C | R, A | | |
| Implementar `limpieza.py` y sus tests | R | A | | |
| Definir los criterios de deduplicación | R, A | C | | |
| Diseñar el modelo de datos y las migraciones | R, A | C | I | |
| Aprobar cambios al esquema de RDS | C | R, A | I | |
| Desplegar los stacks y aplicar las migraciones | R, A | C | | |
| Revisar las DLQ, `rejected/` y las alarmas | I | R, A | | |
| Reprocesar un día (bronce → plata → oro) | C | R, A | | |
| Vigilar costos y el AWS Budget | I | R, A | | |
| Perfilamiento de calidad y cálculo del DQS | I | R, A | I | |
| Mantener el diccionario, el catálogo y el linaje | C | R, A | I | |
| Dar el acceso de solo lectura a la API | C | R, A | | |
| Consultar las estadísticas en la web | | | | R, A |
| Responder a una fuga de datos o a un reclamo de un portal | C | R, A | I | I |
| Revisar y calificar las entregas | I | I | R, A | |

R: responsable (hace el trabajo). A: aprobador (rinde cuentas, uno por actividad). C: consultado. I: informado.

---

## 6. Reglas de calidad implementadas

Las reglas viven en el código. Aquí se resumen por etapa del pipeline, cada una con su dimensión de calidad (las mismas 5 del perfilamiento del Sprint 1) y el archivo donde está implementada. La sección 6.5 dice qué tests las cubren.

### 6.1 En la extracción (PageScraper)

| Regla | Dimensión | Dónde | Efecto |
|---|---|---|---|
| La página debe traer el JSON embebido (`__NEXT_DATA__`, `result-state` o `initialResults`) | Completitud | `portales/*.py` (`PaginaInesperadaError`) | Error → hasta 3 intentos → `pages-to-scrape-dlq`. Detecta bloqueos y cambios del sitio |
| Una página sin anuncios no se guarda | Validez | `page_scraper/handler.py` | Warning en el log. Pasa cuando el portal tiene menos páginas de las que se encolaron |
| PII borrada antes de escribir | Privacidad | `common/pii.py` y `CAMPOS_PII` de cada portal | Ver sección 7 |
| Llave S3 determinística | Unicidad | `page_scraper/handler.py` | Reprocesar sobrescribe y no duplica |

### 6.2 En la limpieza (ValidateAndClean)

**Reglas que rechazan el anuncio** (código del motivo en `rejected/`):

| Motivo | Dimensión | Regla |
|---|---|---|
| `sin_id` | Completitud | El anuncio no trae id del portal |
| `operacion_no_coincide` | Consistencia | La operación de la búsqueda no está entre las que ofrece el anuncio |
| `tipo_fuera_de_catalogo` | Validez | El tipo no es `apartamento`, `apartaestudio`, `casa` ni `casa campestre` |
| `ciudad_fuera_de_alcance` | Validez | La ciudad no es Medellín, Envigado, Itagüí, Sabaneta ni Bello |
| `precio_invalido` | Completitud y validez | No hay precio para la operación, o no es un entero positivo |
| `area_invalida` | Validez | Área ausente o fuera de 10–10.000 m² |
| `precio_m2_fuera_de_rango` | Exactitud | Venta fuera de 0,8–40 M COP/m²; arriendo fuera de 8.000–300.000 COP/m² al mes. Calibrado con datos reales del 2026-10-12 (venta 1,3–16 M, arriendo 19–96 mil), con margen |
| `error_de_mapeo` | Validez | El anuncio tiene una forma inesperada y el adaptador falla. No tumba el resto de la página |

Un anuncio puede tener varios motivos a la vez y todos quedan registrados.

**Reglas que corrigen sin rechazar** (el dato es sospechoso, pero el anuncio sirve):

| Regla | Dimensión | Efecto |
|---|---|---|
| Estrato fuera de 1–6 | Validez | Se vacía |
| Habitaciones, baños o garajes fuera de 0–20 | Validez | Se vacían |
| Administración fuera de 1–10⁹ COP | Validez | Se vacía |
| Coordenadas fuera de la caja del Valle de Aburrá (lat 5,9–6,5; lon −75,8 a −75,3) | Exactitud | Se vacían latitud y longitud |
| Barrio basura (`NA`, `A.S.D`, `otros`, `sin barrio`) o igual a la ciudad | Validez | Se vacía |
| Barrio y sector con mayúsculas, tildes o signos distintos | Consistencia | Se normalizan: sin tildes, mayúscula inicial, `No.2` → `2` |
| Ciudad escrita de varias formas (`medellin`, `MEDELLÍN`) | Consistencia | Se lleva al nombre oficial con tilde |
| Direcciones con abreviaturas distintas (`cl`, `cll`, `cra`, `kr`, `tv`, `nro`) | Consistencia | `direccion_normalizada` con una sola forma |
| Ciencuadras repite la administración en `rentPrice` en anuncios solo de venta | Exactitud | Se ignora `rentPrice` si el anuncio no es de arriendo |

**Otras garantías:**

- La plata se escribe siempre, aunque quede vacía. Así, reprocesar con reglas nuevas no deja anuncios limpios de una versión anterior de las reglas.
- Cada página deja un log JSON con anuncios, limpios, rechazados y el conteo por motivo, que se puede consultar en CloudWatch Logs Insights.

### 6.3 En la carga al oro (DedupeAndPersist)

| Regla | Dimensión | Dónde | Efecto |
|---|---|---|---|
| Un registro por `(portal, listing_id, operacion)` | Unicidad | `UNIQUE` en `anuncios_raw` y upsert | Volver a ver un anuncio actualiza y no duplica |
| Un snapshot por anuncio y día | Unicidad | `PRIMARY KEY (anuncio_id, fecha_id)` | Recargar un día no duplica el hecho |
| Un dato viejo no pisa uno nuevo | Exactitud | Comparación de `scraped_at` en el upsert | Reprocesar un día antiguo no borra precios recientes |
| Fusión entre portales solo si es casi seguro | Unicidad | `persistencia._buscar_inmueble` | Mismo edificio, **portal distinto**, misma operación y tipo, mismas habitaciones y baños, área ±2 %, precio ±1 % y **un solo candidato**. Los proyectos nuevos nunca se fusionan |
| Un anuncio ya visto conserva su inmueble | Consistencia | `persistencia._anuncio_existente` | El inmueble no cambia de un día a otro |
| Edificio solo con coordenadas exactas | Exactitud | `persistencia.coordenadas_exactas` | Un punto aproximado no agrupa apartamentos que no son vecinos |
| Restricciones de la base | Validez | `CHECK (operacion IN ('venta','arriendo'))`, `NOT NULL` y llaves foráneas | La base rechaza lo que se haya escapado de la limpieza |
| Tipo sin catálogo | Validez | `persistencia._tipo_inmueble` | Error: la limpieza y `dim_tipo_inmueble` deben tener los mismos tipos |
| Candado por ciudad | Consistencia | `pg_advisory_xact_lock(hashtext(ciudad))` | Dos cargas a la vez no crean dos veces el mismo edificio |
| Un anuncio que falla no detiene el batch | Completitud | `dedupe_and_persist/handler.py` | Se cuenta, se sigue con el resto y al final el batch falla y va a la DLQ |

### 6.4 En las estadísticas

- Se cuentan **inmuebles, no anuncios**: el mismo apartamento publicado en dos portales vale una vez.
- Se reporta la **mediana**, además del promedio, porque es menos sensible a los valores extremos que quedan dentro de los rangos válidos.
- La oferta "vigente" se mide contra el último día cargado y no contra hoy, para que la web no se quede vacía si el scraping se detiene unos días.

### 6.5 Cobertura de tests

`npm test` en el contenedor de backend (`pytest` + `moto`):

| Archivo | Qué verifica |
|---|---|
| `test_fincaraiz.py`, `test_ciencuadras.py`, `test_metrocuadrado.py` | Extracción, borrado de PII y mapeo con páginas reales recortadas |
| `test_limpieza.py` | Cada motivo de rechazo, los rangos, los catálogos y la normalización de barrios y direcciones |
| `test_page_scraper.py`, `test_listings_finder.py` | Llaves S3, mensajes, páginas vacías y errores |
| `test_validate_and_clean.py` | Plata y rechazados con la misma ruta; plata vacía que se escribe igual |
| `test_dedupe_and_persist.py` | Solo las coordenadas exactas agrupan en edificio, los proyectos nuevos y los anuncios sin edificio nunca se fusionan, y el batch carga solo la fecha pedida, sigue si un anuncio falla y no refresca las vistas sin datos (necesita psycopg2). El upsert idempotente se probó contra Postgres 18 local con la plata real |
| `test_portales_en_vivo.py` | Que los portales no hayan cambiado de formato (`npm run test:vivo`, no corre por defecto) |

Los fixtures son páginas reales con la PII reemplazada por datos falsos, porque el repositorio es público.

---

## 7. Privacidad y control de acceso

### 7.1 Datos personales

Los anuncios traen datos del anunciante (nombre, teléfono, WhatsApp, correo, redes sociales). PropTech no los necesita: solo analiza precios y ubicaciones. Por eso se borran en PageScraper, **antes de escribir en S3**, y ninguna capa los guarda nunca.

| Portal | Campos que se borran | Campos de texto libre donde se ocultan teléfonos y correos |
|---|---|---|
| FincaRaíz | `owner`, `seller`, `socialMediaLinks` | `title`, `description` |
| Ciencuadras | `userId`, `userName`, `contactPhone`, `contactWhatsapp`, `realStateEmail` | — |
| Metrocuadrado | `contactPhone`, `whatsapp`, `whatsappMessage`, `mcontactoinmobiliaria_fijo1`, `mcontactosucursal_celular1`, `data.mnombrevisitor` | `title`, `comment` |

En el texto libre, los celulares colombianos (`3xx xxx xxxx`, con o sin `+57`) y los correos se reemplazan por `[oculto]`. La expresión regular busca solo celulares y no cualquier número largo, para no borrar precios.

Las direcciones y coordenadas son del inmueble, no de una persona, y son públicas en el portal. Se guardan porque hacen falta para agrupar edificios y deduplicar. Si el portal marca la ubicación como aproximada, se respeta (`coordenadas_aproximadas`) y ese anuncio no se agrupa.

### 7.2 Quién accede a qué

| Componente | Puede | No puede |
|---|---|---|
| ListingsFinder | Enviar mensajes a `pages-to-scrape` | Tocar S3 ni RDS |
| PageScraper | Leer su cola; escribir en `raw/` | Leer S3; escribir fuera de `raw/` |
| ValidateAndClean | Leer `raw/`; escribir en `clean/` y `rejected/`; enviar a su DLQ | Tocar RDS |
| DedupeAndPersist | Listar y leer `clean/`; leer el secreto maestro; enviar a su DLQ | Escribir en S3 |
| QueryAPI | Leer el secreto de solo lectura; `SELECT` en RDS | Escribir en RDS; tocar S3 |
| ProfileData | Listar y leer `clean/` y `rejected/`; escribir solo en `profiling/`; leer el secreto de solo lectura (`SELECT` en RDS); publicar métricas solo en el namespace `PropTech/Calidad` | Leer `raw/`; escribir en RDS; publicar en otro namespace |
| Servidor web (EC2) | Leer su bucket de la web (`proptech-web-assets-*`); recibir comandos por Session Manager | Leer los datos de S3; conectarse a RDS (no tiene ningún secreto) |

Los roles están en el `iam.yml` de cada stack (`backend/serverless/pipeline`, `api` y `profiling`, y `frontend/serverless/web`), uno por componente. RDS es público (el patrón del curso, para no pagar un NAT Gateway) y lo protegen el usuario y la contraseña de Secrets Manager con `sslmode=require`.

---

## 8. Métricas de calidad

### 8.1 Primera corrida real (2026-10-25, topes de prueba)

| Métrica | Valor |
|---|---|
| Páginas de bronce | 40 (FincaRaíz 20, Ciencuadras 10, Metrocuadrado 10) |
| Anuncios limpios | 1.081 |
| Anuncios en RDS | 1.078 |
| Inmuebles después de deduplicar | 1.062 (16 fusionados entre portales, 1,5 %) |
| Edificios | 793 (115 con más de un anuncio) |
| Prueba previa de limpieza (413 anuncios, 3 portales) | 409 válidos (99,0 %) |

### 8.2 Perfilamiento del Sprint 1 (dataset sintético)

| Dimensión | Resultado |
|---|---|
| Completitud | 91,7 % |
| Unicidad | 80,2 % (19,78 % de anuncios repetidos entre portales) |
| Validez | 90,2 % |
| Consistencia | 63,6 % |
| Exactitud | 98,7 % |
| **DQS global (ponderado)** | **87,1 / 100** |

El DQS es un promedio ponderado. El promedio simple de las 5 dimensiones daría 84,9.

### 8.3 Cómo medirlas con datos reales

Cuando el pipeline corra a diario, estas métricas salen de AWS. No hay que correr nada en local.

| Métrica | Fuente |
|---|---|
| Tasa de rechazo y conteo por motivo | Logs JSON de ValidateAndClean (CloudWatch Logs Insights) o los objetos de `rejected/` |
| Páginas perdidas | Mensajes en `pages-to-scrape-dlq` |
| Anuncios que no llegaron a RDS | Resumen del batch (`fallidos`) y `dedupe-and-persist-dlq` |
| Tasa de duplicados entre portales | `1 - count(DISTINCT inmueble_id) / count(*)` en `anuncios_raw` |
| Completitud por campo | `count(campo) / count(*)` en `anuncios_raw` (estrato, coordenadas, barrio...) |
| DQS real | ProfileData, cada día: informe en `profiling/<fecha>.json` y métrica `DQS` en CloudWatch (`PropTech/Calidad`) |

Cómo calcula ProfileData cada dimensión (`backend/src/profile_data/calidad.py`):

| Dimensión | Cómo se mide | Fuente |
|---|---|---|
| Completitud | Promedio del % de anuncios que traen cada uno de 11 campos opcionales: barrio, estrato, habitaciones, baños, garajes, coordenadas exactas, dirección, título, foto, administración y fecha de publicación. Los obligatorios (precio, área, tipo, ciudad) no cuentan: ValidateAndClean ya los exige | `clean/` del día |
| Validez | Limpios ÷ (limpios + rechazados) | `clean/` y `rejected/` del día |
| Exactitud | % de anuncios cuyo precio/m² no es atípico: fuera de Q1 − 3·IQR o Q3 + 3·IQR, calculado por separado para venta y arriendo | `clean/` del día |
| Unicidad | Inmuebles distintos ÷ anuncios vistos ese día | `hecho_publicaciones` en RDS |
| Consistencia | % de edificios con 2 o más anuncios ese día en los que todos dicen el mismo barrio | `hecho_publicaciones` + `inmuebles` en RDS |

El DQS es el promedio ponderado: completitud 0,25, validez 0,25, exactitud 0,20, unicidad 0,15 y consistencia 0,15 (`custom.calidad.pesosDqs` en `backend/serverless/profiling/serverless.yml`). Si un día falta una dimensión (por ejemplo, RDS sin datos), su peso se reparte entre las demás y el informe la lista en `dimensiones_sin_datos`. Con los números del Sprint 1 estos pesos dan 86,8; el informe de entonces reportó 87,1 con pesos que no quedaron documentados. **Pendiente: confirmar los pesos con el responsable de calidad.**

La unicidad mide cuánto se repiten **los portales** entre sí, no la base: el oro ya está deduplicado (un inmueble por apartamento, con un anuncio por portal).

Además de las métricas, ProfileData publica `AnunciosLimpios` y `TasaRechazo` por portal. Las alarmas `<portal>-sin-anuncios` del stack `alerts` avisan por correo si un portal trae 0 anuncios limpios en el día o si ProfileData no corre.

