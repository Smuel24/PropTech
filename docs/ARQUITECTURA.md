# PropTech: arquitectura y resumen del proyecto

Plataforma de analítica inmobiliaria para el Valle de Aburrá (Medellín, Envigado, Itagüí, Sabaneta y Bello). Recolecta cada día los anuncios de vivienda en venta y arriendo de **FincaRaíz**, **Ciencuadras** y **Metrocuadrado**, los limpia, los deduplica entre portales y los modela en PostgreSQL. Con eso calcula indicadores de mercado: precio por m² por barrio, evolución mensual y comparación entre zonas, pensados para compradores y arrendatarios.

Es el proyecto de la materia **SI4002, Ingeniería de Datos (Universidad EAFIT)**.

| | |
|---|---|
| Equipo | Samuel Molina Echeverri (arquitectura de datos y pipelines) y David Felipe Rios (gobernanza y calidad de datos) |
| Nube | AWS, `us-east-1` |
| Infraestructura como código | Serverless Framework v4 (genera CloudFormation) |
| Lenguaje | Python 3.13 en AWS Lambda |
| Base de datos | Amazon RDS for PostgreSQL 18 |
| Presupuesto | Free Plan de AWS con créditos (unos $200 en 6 meses) |

---

## 1. Reglas que guían el diseño

1. **Todo corre en la nube.** Desde el PC solo se programa y se despliega. El scraping, la limpieza y la carga se ejecutan en Lambdas.
2. **Todo es infraestructura como código** con Serverless Framework v4. No se crea nada a mano en la consola.
3. **Costo mínimo.** Las Lambdas van fuera de la VPC, para no pagar un NAT Gateway (unos $32 al mes). No hay RDS Proxy ni Multi-AZ, y la instancia es la más pequeña. El gasto lo domina RDS, con unos $15 a $18 al mes.
4. **No se pierden datos.** El crudo se guarda tal cual, y cada etapa que escribe tiene reintentos y una cola DLQ.
5. **Scraping respetuoso.** Una corrida al día por portal, pausas de 3 s entre peticiones, como máximo 2 a la vez y un User-Agent identificable. No se usan APIs con credenciales ajenas y no se evaden bloqueos.
6. **Privacidad.** La PII (nombres, teléfonos y correos de anunciantes) se elimina **antes** de guardar nada en S3.

---

## 2. Vista general

```mermaid
flowchart LR
    EB1["EventBridge<br/>2, 3 y 4 a. m."] --> LF[ListingsFinder]
    LF --> Q[["SQS pages-to-scrape<br/>(+DLQ)"]]
    Q --> PS[PageScraper]
    PS -->|"JSON sin PII"| RAW[("S3 raw/<br/>BRONCE")]
    RAW -->|"evento ObjectCreated"| VC[ValidateAndClean]
    VC --> CLEAN[("S3 clean/<br/>PLATA")]
    VC --> REJ[("S3 rejected/")]
    EB2["EventBridge<br/>6 a. m."] --> DP[DedupeAndPersist]
    CLEAN --> DP
    DP --> RDS[("RDS PostgreSQL<br/>ORO")]
    RDS --> API["API Gateway<br/>+ QueryAPI"] --> WEB["Web<br/>EC2 + nginx"]
    VC -. onFailure .-> DLQ1[[validate-and-clean-dlq]]
    DP -. onFailure .-> DLQ2[[dedupe-and-persist-dlq]]
```

Las horas son de Colombia (UTC−5).

### Capas de datos (medallion)

| Capa | Dónde | Contenido | Para qué |
|---|---|---|---|
| **Bronce** | `s3://…/raw/<portal>/<fecha>/<búsqueda>/pagina-NNN.json` | Cada página de resultados tal como llegó del portal, sin PII | Reprocesar sin volver a scrapear cuando cambian las reglas |
| **Plata** | `s3://…/clean/<misma ruta>` | Los anuncios válidos en un esquema común para los 3 portales | Cargar o recargar la base, y hacer el perfilamiento de calidad |
| (Rechazados) | `s3://…/rejected/<misma ruta>` | Los anuncios descartados con sus motivos | Gobernanza: qué se descartó y por qué |
| **Oro** | RDS PostgreSQL | Modelo en estrella, entidades deduplicadas y vistas de mercado | API y web |

---

## 3. Infraestructura (`infrastructure/serverless/`)

Cada stack es un `serverless.yml` independiente. **Solo se comunican por parámetros SSM** (`/proptech-<stack>/<Nombre>`), nunca con referencias directas entre stacks. La infraestructura (lo que guarda estado) está separada del backend (lo que procesa). Así se puede redesplegar o borrar el código sin arriesgar los datos.

| Stack | Recursos | Publica en SSM |
|---|---|---|
| **storage** | Bucket `proptech-listings-raw-<stage>-<developer>` con versionado (las versiones viejas expiran a los 30 días), cifrado AES256 y acceso público bloqueado | `RawListingsBucketName`, `RawListingsBucketArn` |
| **queue** | `pages-to-scrape` (VisibilityTimeout 360 s) con su DLQ (`maxReceiveCount` 3, retención 14 días). Además, las DLQ de destino `onFailure`: `validate-and-clean-dlq` y `dedupe-and-persist-dlq` | URL, ARN y nombre de cada cola |
| **rds** | PostgreSQL 18.3 en `db.t4g.micro`, 20 GB gp2 cifrados, Single-AZ, acceso público en la VPC por defecto y backups de 1 día. Dos secretos en Secrets Manager: `MasterCredentials` (`proptech_admin`) y `ReadOnlyCredentials` (`proptech_lectura`) | ARN y nombre de los dos secretos, y el endpoint |
| **alerts** | Tópico SNS con suscripción por correo; alarmas de CloudWatch sobre las 3 DLQ y sobre los errores de ListingsFinder (que no tiene DLQ); AWS Budget mensual de $20 que mide el gasto sin restar los créditos, con aviso al 80 % y al 100 % (real y proyectado) | |

**¿Por qué RDS es público?** Las Lambdas están fuera de la VPC para no pagar un NAT Gateway. El acceso se protege con una contraseña generada de 32 caracteres que vive en Secrets Manager y con conexiones obligatoriamente cifradas (`sslmode=require`). Es el patrón de la referencia del curso. Lo dejamos documentado como deuda técnica.

---

## 4. Backend (`backend/`)

### 4.1 Capas de Lambda (`serverless/layers`)

| Capa | Contenido | La usan |
|---|---|---|
| `Scraping` | `requests==2.32.3` | ListingsFinder y PageScraper |
| `Postgresql` | `psycopg2-binary==2.9.10` | DedupeAndPersist y QueryAPI |

### 4.2 Pipeline (`serverless/pipeline`)

Cada Lambda tiene **su propio rol IAM** con el mínimo privilegio (en `iam.yml`).

| Lambda | Disparador | Timeout | Qué hace |
|---|---|---|---|
| **ListingsFinder** | EventBridge diario, uno por portal: FincaRaíz a las 2:00, Ciencuadras a las 3:00 y Metrocuadrado a las 4:00 | 300 s | Arma la lista de búsquedas del portal y encola **una página por mensaje** en `pages-to-scrape`. Fija la `fecha` de la corrida. Si hay más búsquedas que el tope, rota cada día. |
| **PageScraper** | SQS `pages-to-scrape`, `batchSize` 1, `maximumConcurrency` 2 | 60 s | Descarga la página, extrae los anuncios del JSON incrustado en el HTML, **quita la PII** y guarda en `raw/`. |
| **ValidateAndClean** | Evento S3 `ObjectCreated` en `raw/*.json`, 2 reintentos, `onFailure` a su DLQ | 60 s | Traduce cada anuncio al esquema común, lo valida y lo limpia. Escribe `clean/` y `rejected/`. |
| **DedupeAndPersist** | EventBridge diario a las 6:00, 0 reintentos, `onFailure` a su DLQ. También se puede invocar a mano con `{"fecha": "yyyy-mm-dd"}` | 900 s | Carga en RDS todo `clean/<portal>/<fecha>/` con una sola conexión: deduplica, hace upsert, guarda una foto diaria en el hecho y refresca las vistas de mercado. |

**¿Por qué está partido así?** Un portal completo tarda más que los 15 minutos que permite Lambda. Por eso cada Lambda hace un trabajo pequeño y encola el resto (el patrón *split and enqueue* del curso). **La cola lleva páginas y no anuncios**, porque la página de resultados ya trae cada anuncio completo. Bajar el detalle de cada uno multiplicaría por 20 las peticiones al portal.

**¿Por qué no hay cola entre plata y oro?** S3 ya funciona como buffer durable y no hace falta tiempo real. Un batch diario con una sola conexión evita las carreras entre procesos y no presiona al `db.t4g.micro`. Si falla, se recarga el día desde `clean/`, y la carga es idempotente.

### 4.3 QueryAPI (`serverless/api`)

API Gateway REST con 4 rutas GET (`cors: true`) y **una sola Lambda**, `QueryAPI`. El handler elige la consulta según la ruta (`event['resource']`). Una sola Lambda comparte la conexión caliente entre las 4 rutas.

| Endpoint | Lee de | Devuelve |
|---|---|---|
| `/zonas/precio-m2?ciudad=&operacion=&tipo=` | `mv_precio_m2_zona` | Por barrio: inmuebles, promedio, mediana, p25 y p75 del precio/m² |
| `/zonas/{barrio}/evolucion?ciudad=&operacion=&tipo=` | `mv_evolucion_mensual` | Serie mensual del barrio |
| `/comparar?ciudad=&barrios=a,b&operacion=&tipo=` | las dos vistas | 2 a 5 barrios de la misma ciudad, cada uno con sus métricas actuales y su evolución |
| `/anuncios?ciudad=&barrio=&operacion=&tipo=&precio_min=&precio_max=&page=` | `anuncios_raw` + dimensiones | Oferta vigente, 100 por página, ordenada por precio, con `total`, `paginas`, `inmueble_id` y `edificio_id`; sin `payload` ni PII |

- **Seguridad.** Se conecta con `proptech_lectura`, así que la base rechaza cualquier escritura. Su rol IAM solo lee el secreto `ReadOnlyCredentials`. El SQL es fijo y los valores del usuario van como parámetros: no hay inyección. Ciudad, tipo y operación se validan contra los catálogos de `limpieza.py`.
- **Robustez.** `statement_timeout` de 5 s. Al final de cada petición hace rollback, para que la conexión reutilizada no quede con una transacción abierta. Un parámetro inválido da 400 con el motivo. Si falla la base da 500, y el detalle solo va al log.
- **Rendimiento.** Probado el 2026-11-08 contra Postgres 18 local con los fixtures de los 3 portales: todas las rutas responden entre 2 y 13 ms, sin contar el arranque en frío de la Lambda.
- Publica su URL en SSM (`/proptech-backend-api/QueryApiUrl`) para la web.

### 4.4 Web (`frontend/`)

**Por qué nginx y por qué sin load balancer.** Aquí nginx es solo **servidor web**: entrega archivos (HTML, CSS, JS). No hace de proxy ni de balanceador: la lógica vive en la QueryAPI (Lambda), que AWS escala sola, y hay un solo servidor, que no tiene con quién repartir. Un ALB costaría ~$16–18 al mes, más que el EC2, sin aportar nada. Se eligió EC2 en vez de S3 + CloudFront para aprender a operar un servidor.

```
Navegador ── GET http://IP/ ──────────────► nginx (EC2): index.html, app.js, style.css
    └─────── GET https://.../zonas/... ───► API Gateway → QueryAPI → RDS
```

| Pieza | Qué hace |
|---|---|
| Stack `frontend/serverless/web` | Bucket privado con la web, rol IAM (solo leer ese bucket + Session Manager), security group (solo puerto 80), EC2 `t4g.micro` con Amazon Linux 2023 y disco cifrado, IP elástica, parámetros SSM (`WebUrl`, bucket, ID de la instancia) |
| UserData | Instala nginx, crea `proptech-sync` (baja la web del bucket), escribe `nginx.conf` y activa los parches de seguridad automáticos (`dnf-automatic`) |
| `nginx.conf` | gzip, `server_tokens off`, CSP (solo scripts propios y llamadas a la API), `X-Frame-Options`, `nosniff`, HTML y `config.js` sin caché, `/salud` |
| `publish.sh` | `config.js` con la URL de la API desde SSM, sube `src/` y ordena sincronizar por SSM Run Command |
| `src/` | HTML/CSS/JS sin framework. 4 vistas: precio/m² por barrio (tabla ordenable con barra), evolución (gráfica SVG + tabla), comparar 2 a 5 barrios (color fijo por barrio) y buscador (100 por página, agrupado por edificio; un inmueble en varios portales = una tarjeta con un enlace por portal) |

Sin SSH: a la consola del servidor se entra con Session Manager. El texto de los portales se inserta siempre como texto (nunca como HTML) y solo se aceptan enlaces `http(s)`.

### 4.5 Portales (`src/common/portales/`)

Cada portal es un adaptador con la misma interfaz. Agregar un portal no obliga a tocar las Lambdas.

| Portal | De dónde salen los datos | Paginación |
|---|---|---|
| FincaRaíz | `__NEXT_DATA__` (Next.js) | Sí, `/paginaN` (tope `maxPages`) |
| Ciencuadras | `<script id="result-state">` (Angular TransferState) | No: recorre unas 3.500 búsquedas por barrio, tomadas de su sitemap |
| Metrocuadrado | `initialResults` repartido en `self.__next_f.push` (Next.js App Router) | No: toma el primer bloque de cada búsqueda |

Ciencuadras y Metrocuadrado solo paginan a través de APIs que exigen credenciales. **Decidimos no usarlas**, porque saltarse la autenticación va contra sus términos.

Los topes están en `custom.scraping` del `serverless.yml`: `maxPages` y `maxBusquedas`. Para pruebas son 2 y 10; para uso normal, 20 y 400.

### 4.6 Limpieza (`src/common/limpieza.py`)

La misma para los 3 portales. Cada adaptador solo renombra campos (`mapear_a_esquema_comun`).

**Se rechaza** el anuncio (va a `rejected/` con su motivo):

| Motivo | Regla |
|---|---|
| `sin_id` | No trae identificador |
| `operacion_no_coincide` | No ofrece la operación de la búsqueda |
| `tipo_fuera_de_catalogo` | No es apartamento, apartaestudio, casa ni casa campestre |
| `ciudad_fuera_de_alcance` | Está fuera de las 5 ciudades del Valle de Aburrá |
| `precio_invalido` | No tiene precio, o el precio es 0 o negativo |
| `area_invalida` | El área está fuera de 10–10.000 m² |
| `precio_m2_fuera_de_rango` | Venta fuera de 0,8–40 M COP/m²; arriendo fuera de 8 mil–300 mil COP/m² al mes |
| `error_de_mapeo` | El JSON tiene una forma inesperada |

**Se vacía** el dato, sin rechazar el anuncio, cuando es sospechoso: estrato fuera de 1–6, habitaciones o baños fuera de 0–20, coordenadas fuera del Valle de Aburrá o barrios basura (`NA`, `A.S.D`, o la ciudad puesta como barrio).

**Se normalizan** la ciudad (con tilde), el barrio (sin tildes, en formato título) y la dirección (`Cra 43A No. 1-50` → `carrera 43a # 1-50`). Además se calcula **`precio_m2 = precio / área`**. En venta es el precio total; en arriendo, el canon mensual.

### 4.7 Deduplicación (`src/dedupe_and_persist/persistencia.py`)

| Caso | Solución |
|---|---|
| El mismo anuncio, procesado dos veces | Upsert por `(portal, listing_id, operacion)`. Un mensaje viejo no sobrescribe datos más nuevos, porque se compara `scraped_at`. |
| El mismo anuncio en días distintos | No es un duplicado, es historia: va un snapshot diario al hecho, con llave `(anuncio_id, fecha_id)`. |
| El mismo apartamento en varios portales | Se fusiona en un **inmueble** solo si se cumple todo esto: mismo edificio, portal distinto, misma operación y tipo, mismas habitaciones y baños, área ±2%, precio ±1% y **un único candidato**. Los proyectos nuevos nunca se fusionan. |
| Apartamentos parecidos en el mismo edificio | No se fusionan. Se agrupan en un **edificio**, que reúne los anuncios con coordenadas exactas a menos de 30 m. La web los muestra juntos para que el usuario compare. |

El criterio general es **ante la duda, no fusionar**. Un error de deduplicación nunca debe esconder un apartamento real. Además, las estadísticas usan la mediana, que es robusta a un duplicado que no se detecte.

---

## 5. Modelo de datos (RDS PostgreSQL)

Las migraciones están en `backend/database/rds/` y se aplican con Alembic usando `migrate.sh`.

```mermaid
erDiagram
    dim_ubicacion ||--o{ edificios : ""
    dim_ubicacion ||--o{ inmuebles : ""
    dim_tipo_inmueble ||--o{ inmuebles : ""
    edificios ||--o{ inmuebles : "agrupa"
    inmuebles ||--o{ anuncios_raw : "uno o varios portales"
    anuncios_raw ||--o{ hecho_publicaciones : "snapshot diario"
    dim_tiempo ||--o{ hecho_publicaciones : ""
    dim_ubicacion ||--o{ hecho_publicaciones : ""
    dim_tipo_inmueble ||--o{ hecho_publicaciones : ""
```

| Tabla | Rol |
|---|---|
| `dim_ubicacion` | Ciudad, barrio y sector. Única por `(ciudad, barrio)` |
| `dim_tipo_inmueble` | Catálogo de los 4 tipos |
| `dim_tiempo` | Un día por fila, con id `yyyymmdd`. Precargada de 2026 a 2030 |
| `edificios` | Grupos de anuncios a menos de 30 m del mismo punto |
| `inmuebles` | El inmueble físico, ya deduplicado |
| `anuncios_raw` | Último estado de cada anuncio, con el crudo en **JSONB**, `first_seen` y `last_seen` |
| `hecho_publicaciones` | **Hecho**: una foto por anuncio por día, con precio, área y precio/m² |

| Migración | Contenido |
|---|---|
| `0001_esquema` | Tablas, `pg_trgm`, la función `distancia_m` (haversine) y el rol `proptech_lectura` (sin login hasta que `migrate.sh` le asigna la contraseña de su secreto) |
| `0002_indices` | **Optimización 1: índices** |
| `0003_vistas_mercado` | **Optimización 2: vistas materializadas** |

### Optimizaciones de base de datos

**1. Índices.** Cada uno responde a una consulta concreta:

| Índice | Consulta que acelera |
|---|---|
| `edificios (latitud, longitud)` | Buscar el edificio más cercano: primero filtra por una caja de coordenadas y después calcula la distancia exacta |
| `inmuebles (edificio_id, operacion, tipo_inmueble_id)`, parcial | Buscar candidatos a "mismo apartamento" dentro de un edificio |
| `anuncios_raw (inmueble_id)` | Encontrar los anuncios de un inmueble |
| `anuncios_raw (ubicacion_id, operacion, tipo_inmueble_id, precio)` | El buscador de anuncios de la API |
| `anuncios_raw (last_seen)` | Seleccionar los anuncios vigentes para las vistas de mercado |
| GIN `gin_trgm_ops` sobre `direccion_normalizada` | Búsqueda difusa de direcciones (similitud de texto) |
| `hecho_publicaciones (ubicacion_id, operacion, tipo_inmueble_id, fecha_id)` | Series de tiempo por zona |

**2. Vistas materializadas para el análisis de mercado.** La mediana obliga a ordenar todos los precios de cada zona, y calcularla en cada consulta sería lento. Como los datos llegan una vez al día, se precalcula al final del batch con `REFRESH MATERIALIZED VIEW CONCURRENTLY`: la API sigue leyendo la versión anterior mientras se refresca, y después solo lee filas ya resumidas.

| Vista | Contenido |
|---|---|
| `mv_precio_m2_zona` | La oferta vigente (anuncios vistos en los 30 días anteriores al último día cargado), con **un precio por inmueble**. Por barrio, operación y tipo: cantidad de inmuebles, promedio, **mediana**, p25 y p75 del precio/m² |
| `mv_evolucion_mensual` | Se calcula desde el hecho y `dim_tiempo`, con **un valor por inmueble y mes**. Da la mediana mensual del precio/m² por barrio |

Las dos vistas cuentan **inmuebles y no anuncios**: el mismo apartamento publicado en 2 portales pesa una sola vez.

**Comparativo antes/después** de las dos optimizaciones, con tiempos y planes de ejecución: [BENCHMARK.md](BENCHMARK.md) (por ejemplo, el buscador de anuncios pasa de ~80 ms a ~0,05 ms con índices, y la evolución mensual de ~2,4 s a ~0,05 ms con la vista materializada).

---

## 6. Calidad, pruebas y observabilidad

- **Tests:** `pytest` + `moto` en `backend/tests/` (97 tests). Cubren cada adaptador con páginas reales recortadas y PII falsa (el repo es público), la limpieza, cada Lambda y el batch. Hay tests en vivo contra los portales (`npm run test:vivo`) que no corren por defecto.
- **SQL probado** contra PostgreSQL 18 real, con la plata real de S3: 1.081 registros, 0 errores y recarga idempotente.
- **Logs estructurados** en JSON (conteos por motivo de rechazo y resumen del batch), que se pueden consultar con CloudWatch Logs Insights.
- **Formato y lint:** `yapf`, `isort` y `pylint`, con la configuración en `backend/pyproject.toml`.

### Primera corrida real (2026-10-25, topes de prueba)

| Métrica | Valor |
|---|---|
| Páginas de bronce | 40 (FincaRaíz 20, Ciencuadras 10, Metrocuadrado 10) |
| Anuncios limpios | 1.081 |
| Anuncios en RDS | 1.078 |
| Inmuebles, después de deduplicar | 1.062 (16 fusionados entre portales) |
| Edificios | 793 (115 con más de un anuncio) |
| Ejemplo de mediana de venta de apartamentos | El Poblado 12,8 M COP/m², Laureles 8,1 M, Boston 4,7 M |

Los 3 portales responden desde las IPs de AWS: ninguno nos bloqueó.

---

## 7. Costos estimados (por mes)

| Servicio | Costo |
|---|---|
| RDS `db.t4g.micro` + 20 GB | ~$12–15 |
| IP pública de RDS | ~$3,6 |
| Secrets Manager (2 secretos) | ~$0,80 |
| Lambda, SQS, S3, EventBridge, SSM y CloudWatch | < $1 con este volumen |
| **Total actual** | **~$17–20** |
| Web en EC2 (`t4g.micro` + IP fija + 8 GB) | +~$10 |

---

## 8. Estado y pendientes

| Componente | Estado |
|---|---|
| Stacks storage, queue y rds | ✅ Desplegados |
| Capas y pipeline (4 Lambdas) | ✅ Desplegados y corriendo a diario |
| Migraciones (esquema, índices y vistas) | ✅ Aplicadas en RDS |
| QueryAPI (`/zonas/precio-m2`, `/zonas/{barrio}/evolucion`, `/comparar`, `/anuncios`) | 🛠️ Construido y probado contra Postgres 18 local, falta desplegar |
| Web (EC2 + nginx, tarjetas agrupadas por edificio) | 🛠️ Construida y probada en local (nginx con la misma configuración, API y Postgres 18), falta desplegar |
| Stack alerts (correo de las DLQ y de ListingsFinder + Budget) | 🛠️ Construido, falta desplegar |
| Lambda de perfilamiento de calidad (DQS) | ⏳ Pendiente |
| Catálogo oficial de barrios (polígonos) | ⏳ Pendiente |
| CI en GitHub Actions | ⏳ Pendiente |

Para desplegar desde cero, ver [DESPLIEGUE.md](DESPLIEGUE.md).
