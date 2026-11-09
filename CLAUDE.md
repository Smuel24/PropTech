# CLAUDE.md: PropTech — Plataforma de Analítica Inmobiliaria

## Qué es este proyecto

Proyecto de la materia SI4002 (Universidad EAFIT). Plataforma en AWS que recolecta automáticamente anuncios de vivienda (venta y arriendo) de portales inmobiliarios colombianos, los limpia, los deduplica entre portales, los modela en PostgreSQL (JSONB + esquema en estrella) y los expone en una web con indicadores de precio por m², evolución en el tiempo y comparación entre zonas, pensada para personas particulares (compradores y arrendatarios).

- Equipo: Samuel Molina Echeverri (Arquitecto de Datos / Pipelines) y David Felipe Rios (Gobernanza y Calidad de Datos / DataOps).
- Repositorio: https://github.com/Smuel24/PropTech (el profesor, `jurest82`, debe tener acceso de colaborador).
- Estado: Sprint 1 entregado. Pipeline (4 Lambdas) desplegado en AWS (confirmado por Samuel el 2026-10-26). QueryAPI, web, CI y perfilamiento construidos (2026-11-08); falta desplegar api, profiling, web y alerts.

## Reglas del curso (no negociables)

- **Todo corre en la nube.** Se programa y se despliega desde el PC, pero ninguna función, script de procesamiento ni scraping se ejecuta localmente. Toda la lógica vive en Lambdas desplegadas en AWS.
- **Todo es infraestructura como código con Serverless Framework v4.** No se usa Terraform, ni AWS SAM, ni CDK. Cada recurso de AWS se define en un `serverless.yml` (que genera CloudFormation). Nada se crea a mano en la consola, salvo lo que CloudFormation no permite.
- **Presupuesto**: cuenta nueva de AWS con el Free Plan basado en créditos (~$100 iniciales + $20 por cada actividad de onboarding, ~$200 en total; la cuenta se cierra a los 6 meses o al agotar créditos). Cada decisión debe minimizar costo. Ver "Costos y trampas a evitar".
- **Proyecto de referencia del profesor**: `jurest82/Data-Engineering-Course` (rama `develop`). Es la plantilla de convenciones. Ante cualquier duda de estructura, nombres, IAM, capas, despliegue o estilo, copiar lo que hace ese repo en vez de inventar. Está clonado en `../Data-Engineering-Course/`: **ojo, el checkout local está en el tag `class-6th`, no en `develop`**. Leer los archivos de `develop` con `git show origin/develop:<ruta>` (o hacer `git checkout develop` allá) antes de copiar nada. Leer su `CLAUDE.md`, sus `README.md` y sus stacks antes de escribir código nuevo.

### Lo que la referencia NO tiene (hay que construirlo, no "copiarlo")

Verificado contra `origin/develop` el 2026-10-12. Estas piezas se mencionan en este documento pero no existen en el repo del profesor, así que se diseñan desde cero siguiendo su estilo:

- `frontend/`. La referencia dice explícitamente que no tiene frontend.
- Credenciales `ReadOnlyCredentials` / rol de solo lectura en RDS.
- Parameter group de `pg_cron` (la referencia no tiene parameter group; no hay nada que quitar).
- Tests con `pytest` + `moto` (la referencia solo tiene fixtures y scripts `.sh` de prueba manual).
- CI en `.github/workflows/`.

Lo que sí existe y se copia: devcontainers, `.envs/`, `architecture.js`, stacks `infrastructure/serverless/{storage,queue,secrets,rds,alerts}`, `backend/serverless/{layers,batch}`, `backend/src/common/postgres.py`, `pyproject.toml`. La referencia usa yoyo para migraciones; **aquí se decidió Alembic** (2026-10-12).

## Cómo trabajar en este repositorio

- **Claude nunca ejecuta despliegues** (`serverless deploy`, `./deploy.sh`), migraciones contra la base desplegada ni otros comandos que cambien estado en AWS. Escribe el código, da el comando exacto y deja que el desarrollador lo ejecute. Diagnósticos de solo lectura (`serverless print`, `serverless package`, `cfn-lint`, consultas `SELECT`) sí están permitidos.
- **`git commit` y `git push origin main` sí los hace Claude** (autorizado por Samuel el 2026-10-26), revisando antes que no se suba ninguna credencial (el repo es público).
- **El objetivo es aprender**: ir paso a paso, un stack o una Lambda a la vez, explicar el porqué de cada decisión y esperar confirmación antes del siguiente paso. El profesor es un ejemplo, no una camisa de fuerza: se puede salir de su patrón si la decisión se justifica.
- Igual que en el proyecto del profesor, cada subproyecto (`backend`, `infrastructure`, `frontend`) tiene su devcontainer, `docker-compose.yml`, `entrypoint.sh` y `.envs/` (`aws.env`, `sls.env`, `config.env`). Copiar esa configuración del repo de referencia.
- Variables de entorno clave: `DEPLOY_APP=proptech`, `DEVELOPER` (usuario del correo sin dominio, evita colisiones de nombres en dev), `SERVERLESS_ACCESS_KEY` (licencia del CLI, sin `org:`/`app:` en los `serverless.yml`), credenciales AWS, `ALERTS_EMAIL`, `DEFAULT_VPC_ID`, `DEFAULT_VPC_SUBNET_IDS`.
- Región: `us-east-1`. Runtime: `python3.13`. Arquitectura resuelta con `${file(../architecture.js):get}` como en la referencia.
- Python formateado con `yapf` (+ `isort`), lint con `pylint` (configuración en `pyproject.toml`, copiar de la referencia). Tests con `pytest` + `moto` en `backend/tests/` (`npm test`; `pythonpath = ["."]` en `pyproject.toml`). Antes de subir: `npm run format:check`, `npm run lint` (pylint estricto en `src/`; en `tests/` apaga las reglas que chocan con los fixtures de pytest) y `npm test`. La CI (`.github/workflows/ci.yml`, GitHub Actions) corre exactamente esos 3 comandos en cada push a `main` y en cada PR, más `format:check` de `infrastructure` y `frontend`; no usa credenciales de AWS. Los handlers leen variables de entorno y crean clientes boto3 al importarse, por eso los tests los reimportan dentro de `mock_aws()` (`importar_handler` en `conftest.py`).
- Los `handler.py` y las migraciones no llevan docstring (convención de la referencia).
- Commits con Conventional Commits (`feat:`, `fix:`, `chore:`, `docs:`, `refactor:`).

## Estructura del monorepo

```
backend/
  serverless/
    architecture.js
    layers/       # Scraping (requests), Postgresql (psycopg2-binary)
    pipeline/     # ListingsFinder, PageScraper, ValidateAndClean, DedupeAndPersist
    api/          # QueryAPI (API Gateway REST + Lambda)
    profiling/    # ProfileData: calidad de datos diaria (DQS) -> s3 profiling/ + métricas
  src/
    common/       # compartido: http.py, pii.py, fechas.py, portales/, postgres.py...
    listings_finder/
    page_scraper/
    validate_and_clean/
    dedupe_and_persist/
    query_api/
    layers/<nombre>/requirements.txt
  database/rds/
    # Alembic (decidido 2026-10-12, en vez del yoyo de la referencia):
    # alembic.ini, env.py, versions/000N_*.py y migrate.sh.
  tests/
infrastructure/
  serverless/
    storage/      # bucket S3 de datos crudos
    queue/        # colas SQS + DLQ del pipeline
    rds/          # instancia PostgreSQL + secretos
    alerts/       # SNS email + alarmas CloudWatch + AWS Budget
frontend/           # (fase posterior) EC2 + nginx; src/ con index.html, style.css, app.js, api.js
docs/               # diagramas de arquitectura
```

Los stacks se comunican solo por parámetros SSM (`${ssm:/proptech-<stack>/<Nombre>}`), nunca con `!Ref` entre stacks. Los roles IAM de las Lambdas viven en el `iam.yml` del stack de backend correspondiente (un rol por Lambda, mínimo privilegio), nunca en `infrastructure`.

## Arquitectura

```
EventBridge (1 regla diaria por portal)
  -> ListingsFinder (Lambda)            cuenta las páginas de cada búsqueda
  -> SQS pages-to-scrape (+DLQ)         un mensaje por PÁGINA de resultados
  -> PageScraper (Lambda)               baja la página, quita PII, guarda JSON
  -> S3 raw/<portal>/<yyyy-mm-dd>/<operacion>-<tipo>-<ciudad>/pagina-NNN.json   BRONCE
  -> ValidateAndClean (Lambda, evento S3 ObjectCreated, con DLQ de fallos)
  -> S3 clean/<misma ruta> (+ rejected/<misma ruta>)                            PLATA
  -> DedupeAndPersist (Lambda batch, EventBridge diario 6 a. m., con DLQ)  dedup + upsert
  -> RDS PostgreSQL                     anuncios_raw (JSONB) + modelo estrella  ORO
  -> QueryAPI (API Gateway + Lambda)    solo lectura
  -> Web (EC2 con nginx; fase posterior)
Transversal: CloudWatch alarmas sobre las DLQ -> SNS email; AWS Budget; Secrets Manager + SSM.
```

### Por qué está partido así

El scraping completo de un portal puede tardar mucho más que el límite de 15 minutos de Lambda. Por eso se usa el mismo patrón del pipeline batch del profesor (`SplitAndEnqueue -> SQS -> ValidateAndPersist`): cada Lambda hace un trabajo pequeño y encola el resto. Ninguna ejecución individual dura más de unos segundos o pocos minutos. Además, el patrón del curso exige una cola con DLQ delante de cada Lambda que escribe, para no perder registros.

**Capas medallion (decidido 2026-10-25):** bronce (`raw/`, el crudo sin PII), plata (`clean/`, lo limpio en JSON) y oro (RDS). Entre plata y oro **no hay cola**: S3 ya es el buffer durable (sin límite de 14 días) y no hay afán de tiempo real, así que la carga a RDS es un **batch diario** con una sola conexión (sin carreras ni presión sobre el `db.t4g.micro`). Si falla, se recarga el día desde `clean/` (upsert idempotente).

**La cola lleva páginas, no anuncios** (decidido 2026-10-12): la página de resultados de FincaRaíz ya trae cada anuncio completo (precio, área, dirección, latitud/longitud, estrato, habitaciones). Bajar el detalle de cada anuncio serían ~20 veces más peticiones al portal, más riesgo de bloqueo y una Lambda más, sin datos nuevos. Un "detalle por anuncio" solo se agrega para un portal cuyos resultados no traigan los datos.

### Componentes

**1. ListingsFinder** (`backend/serverless/pipeline`) — ✅ construido
- Disparador: un evento `schedule` de EventBridge por portal, escalonados una hora, con `input: { portal }`: FincaRaíz 07:00 UTC (2:00 a. m. Colombia), Ciencuadras 08:00, Metrocuadrado 09:00.
- Pide las búsquedas al adaptador (`listar_busquedas(descargar)`). Si hay más de `MAX_BUSQUEDAS`, toma un bloque distinto cada día (rotación por fecha) para recorrerlas todas en varios días. Portal paginado: baja la página 1, lee el total y encola `min(total, MAX_PAGES)` páginas. Portal no paginado: encola 1 página sin descargar nada. Mensaje: `{portal, busqueda, pagina, fecha}`, con `send_message_batch` de 10 en 10.
- La `fecha` (hora Colombia) se fija aquí y viaja en el mensaje: toda la corrida cae en la misma carpeta aunque se procese tras medianoche.
- Si una búsqueda falla sigue con las demás y al final lanza error (métrica `Errors`). `maximumRetryAttempts: 0` para no re-encolar todo.
- Timeout 300 s, pausa de 3 s tras cada descarga (incluidos los sitemaps de Ciencuadras).

**2. PageScraper** — ✅ construido
- Disparador: SQS `pages-to-scrape`, `batchSize: 1`, `maximumConcurrency: 2`.
- **No usar `reservedConcurrency`**: en cuentas nuevas el límite de concurrencia de la cuenta suele ser 10 y AWS no permite reservar si quedan menos de 10 sin reservar.
- Baja la página, extrae los anuncios, **quita la PII antes de guardar** (`owner`, `seller`, `socialMediaLinks`; celulares y correos ocultos en título/descripción) y guarda en S3 con llave determinística (reprocesar sobrescribe, no duplica). Pausa de 3 s tras cada petición.
- Página sin `__NEXT_DATA__` (bloqueo o cambio del sitio) -> error -> reintentos -> DLQ. Página vacía (más allá del final) -> warning, no guarda nada.
- Timeout 60 s.

**3. ValidateAndClean** — ✅ construido
- Disparador: evento S3 `ObjectCreated` con prefijo `raw/` y sufijo `.json` (`existing: true`). `maximumRetryAttempts: 2` y destino `onFailure` a la cola `validate-and-clean-dlq` (si no, una invocación asíncrona que falla se pierde).
- Cada objeto es una página: procesa la lista `anuncios`. Cada portal traduce con `mapear_a_esquema_comun()` (solo renombra y convierte); toda la limpieza vive en `src/common/limpieza.py`, igual para los 3.
- Catálogos: ciudades (las 5 del Valle de Aburrá; Rionegro y otras se rechazan) y tipos (`apartamento`, `apartaestudio`, `casa`, `casa campestre`). Barrio y sector se normalizan como texto (sin tildes, `No.2`/`NO2` -> `2`) y se vacían valores basura (`NA`, `A.S.D`, la ciudad puesta como barrio). Falta un catálogo cerrado de barrios oficiales (pendiente).
- La operación sale de la **búsqueda**: hay anuncios "Venta y Arriendo" / "Arriendo o venta" y se toma el precio que corresponde. Ojo Ciencuadras: en anuncios solo de venta `rentPrice` repite la administración.
- Rechaza (motivos): `sin_id`, `operacion_no_coincide`, `tipo_fuera_de_catalogo`, `ciudad_fuera_de_alcance`, `precio_invalido`, `area_invalida` (fuera de 10–10.000 m²), `precio_m2_fuera_de_rango` (venta 0,8–40 M; arriendo 8 mil–300 mil COP/m² al mes; calibrado con datos reales del 2026-10-12), `error_de_mapeo`. Datos sospechosos que no invalidan el anuncio (estrato fuera de 1–6, coordenadas fuera del Valle de Aburrá) se vacían.
- Genera `precio_m2` y `direccion_normalizada` (minúsculas, sin tildes, `cl/cll` -> `calle`, `cra/kr` -> `carrera`, `tv` -> `transversal`, `no/nro` -> `#`).
- Escribe la plata en `clean/<misma ruta>` como `{fuente, anuncios: [...]}`: cada anuncio limpio con `portal`, `fecha`, `scraped_at`, `fuente_s3_key` y el crudo en `payload`. Se escribe siempre, aunque quede vacía, para que reprocesar con reglas nuevas no deje limpios viejos. Los rechazados van a `rejected/<misma ruta>` con sus motivos. Log JSON con conteos por motivo.
- En datos reales (413 anuncios, 3 portales, venta/arriendo, Medellín/Envigado) pasan 409.

**4. DedupeAndPersist** — ✅ construido. SQL probado el 2026-10-26 contra Postgres 18 local con la plata real (1.081 registros, 0 errores, recarga idempotente: mismos conteos; 16 inmuebles fusionados entre portales, 115 edificios con más de un anuncio). Al final del batch refresca las vistas de mercado.
- Disparador: **batch diario**, EventBridge `cron(0 11 * * ? *)` (6 a. m. Colombia, después del scraping de los 3 portales). Lee todo `clean/<portal>/<fecha>/` (fecha de hoy en Colombia, o `{"fecha": "yyyy-mm-dd"}` a mano para recargar un día). Un anuncio que falla no detiene el resto; al final lanza error si hubo fallos. `maximumRetryAttempts: 0` y destino `onFailure` a `dedupe-and-persist-dlq`. Timeout 900 s. Capa `Postgresql`. Credenciales: secreto maestro por nombre (`common/postgres.py`, reconecta si RDS se reinició, `sslmode=require`). Lógica en `src/dedupe_and_persist/persistencia.py`.
- **Edificios (decidido 2026-10-12):** en un edificio los apartamentos suelen ser iguales en área, habitaciones y baños, así que esas señales no separan unidades. Por eso los anuncios con coordenadas exactas se agrupan en `edificios` (a menos de 30 m del mismo punto) y **la web muestra el grupo completo** para que el usuario compare; un error de deduplicación nunca esconde un apartamento. Sin coordenadas exactas (`coordenadas_aproximadas`), sin edificio.
- **Inmueble (deduplicación conservadora):** solo se fusiona con un inmueble existente si es casi seguro: mismo edificio, portal distinto (un portal nunca se fusiona consigo mismo), misma operación y tipo, mismas habitaciones y baños, área ±2%, precio ±1% y **un solo candidato**. Proyectos nuevos (`es_nuevo`) nunca se fusionan. Ante la duda, inmueble nuevo. Las estadísticas usan mediana.
- Concurrencia: `pg_advisory_xact_lock(hashtext(ciudad))` durante la búsqueda e inserción de edificio/inmueble (con el batch hay una sola ejecución, pero protege si se corre a mano mientras corre la programada).
- Upsert idempotente en `anuncios_raw` por `(portal, listing_id, operacion)`: la operación va en la llave porque un anuncio "Venta y Arriendo" sale en las dos búsquedas con precios distintos. `first_seen`/`last_seen` con LEAST/GREATEST; un mensaje viejo reprocesado no pisa datos más nuevos (compara `scraped_at`). Un anuncio ya visto se queda en su inmueble.
- Hecho: un snapshot por anuncio por día, `UNIQUE (anuncio_id, fecha_id)`.

**5. QueryAPI** (`backend/serverless/api`) — 🛠️ construido 2026-11-08, falta desplegar
- API Gateway REST (eventos `http`, `cors: true`) + una Lambda (`src/query_api/`: `handler.py` enruta por `event['resource']`, `consultas.py` valida y consulta), con el usuario de solo lectura de RDS (rol IAM que solo lee `ReadOnlyCredentials`). `statement_timeout` 5 s, rollback al final de cada petición, 400 si un parámetro no sirve, 500 sin detalle si falla la base. SQL fijo con parámetros (`%s`), nunca texto del usuario pegado.
- Ciudad, tipo y barrio se normalizan con `common/limpieza.py`, igual que al limpiar. El barrio se pide siempre con su ciudad (la llave es `(ciudad, barrio)`).
- Endpoints (todos GET, respuestas JSON; `ciudad` y `operacion` obligatorios, `tipo` opcional):
  - `/zonas/precio-m2?ciudad=&operacion=&tipo=`: de `mv_precio_m2_zona`, inmuebles, promedio, mediana, p25 y p75 por barrio.
  - `/zonas/{barrio}/evolucion?ciudad=&operacion=&tipo=`: de `mv_evolucion_mensual`, serie mensual del barrio.
  - `/comparar?ciudad=&barrios=a,b,c&operacion=&tipo=`: 2 a 5 barrios de la misma ciudad, cada uno con sus métricas actuales y su evolución mensual.
  - `/anuncios?ciudad=&barrio=&operacion=&tipo=&precio_min=&precio_max=&page=`: oferta vigente (vista en los 30 días anteriores al último cargado), 100 por página, ordenada por precio, con `total` y `paginas`; trae `inmueble_id` y `edificio_id` para agrupar por edificio, sin `payload` ni PII.
- Meta de rendimiento: < 500 ms por consulta (índices adecuados en el modelo estrella).
- Publica su URL en SSM (`/proptech-backend-api/QueryApiUrl`) para que el frontend la inyecte.

**6. Web** (`frontend/`) — 🛠️ construida 2026-11-08, probada en local, falta desplegar
- **Decidido 2026-10-12: EC2 con nginx**, para aprender a desplegar y operar un servidor web. Solo sirve archivos estáticos; la lógica sigue en la API (Lambda), así no se rompe la regla del curso. Sin load balancer: hay un solo servidor y la API ya escala sola (un ALB costaría más que el EC2).
- Alternativas evaluadas: S3 + CloudFront (~$0, sin mantenimiento) y Amplify Hosting.
- Stack `frontend/serverless/web` (servicio `frontend-web`): bucket privado con la web, rol IAM (leer ese bucket + `AmazonSSMManagedInstanceCore`), security group solo puerto 80 (sin SSH: Session Manager), EC2 `t4g.micro` Amazon Linux 2023 ARM (AMI desde el SSM público; una AMI nueva reemplaza la instancia), disco gp3 cifrado, IP elástica, SSM `WebUrl`, `WebAssetsBucketName`, `WebServerInstanceId`. ~$10/mes. Solo HTTP hasta tener dominio.
- UserData: instala nginx, escribe `nginx.conf` (gzip, `server_tokens off`, CSP, HTML y `config.js` sin caché, `/salud`), crea `/usr/local/bin/proptech-sync` (`aws s3 sync` del bucket) y activa `dnf-automatic` (parches de seguridad; no fatal).
- `frontend/publish.sh`: escribe `config.js` con la URL de la API desde SSM, agrega `?v=<fecha>` a CSS/JS, sube `src/` al bucket y ordena `proptech-sync` por SSM Run Command.
- Contenedor `PropTechFrontend` (imagen `img-frontend`); reutiliza `infrastructure/.envs/config.env`.
- `src/`: HTML/CSS/JS sin framework ni librerías (gráficas SVG a mano en `graficas.js`, por la CSP). `api.js` envuelve los 4 endpoints. Vistas: tabla de precio/m² por barrio (ordenable, marca "pocos datos" con < 3 inmuebles), evolución (gráfica + tabla), comparar 2 a 5 barrios (precarga los 2 con más datos; color fijo por barrio) y buscador (100 por página, agrupado por edificio; el mismo inmueble en varios portales es una tarjeta con un enlace por portal). Texto de los portales siempre con `textContent`; solo enlaces http(s). Paleta validada para daltonismo, modo claro y oscuro.

**7. Registro de usuarios** — fase 2
- Amazon Cognito (User Pool + Managed Login) en un stack `infrastructure/serverless/auth`. API Gateway valida el token (Cognito authorizer) solo en las rutas de usuario; las estadísticas siguen públicas.
- Postgres guarda los datos de la app (favoritos, alertas) por el `sub` de Cognito; nunca contraseñas. Requiere política de privacidad (Ley 1581). Alertas por correo implican SES y otra Lambda diaria.

## Fuentes de datos (portales)

Prioridad 1 (mínimo exigido: 3 fuentes):

- **FincaRaíz** (fincaraiz.com.co): el de mayor tráfico en Colombia. Ya existe lógica de extracción funcional (ver "Estado actual").
- **Metrocuadrado** (metrocuadrado.com): segundo en tráfico; mucho traslape con FincaRaíz. ✅ Adaptador construido: solo los ~50–65 anuncios del HTML por búsqueda (20 búsquedas), sin paginar.
- **Ciencuadras** (ciencuadras.com): tercero en tráfico; buena oferta de vivienda usada. ✅ Adaptador construido: URLs de búsqueda por barrio de su sitemap (~3.500 entre venta y arriendo en las 5 ciudades), 20 anuncios c/u.

Opcional: Espacio Urbano (espaciourbano.com), clasificado fuerte en Medellín y el Valle de Aburrá.

Descartados: Facebook Marketplace y grupos, y foros/comunidades (requieren login, sus términos prohíben scraping y los datos no traen precio ni área estructurados).

Reglas de scraping:

- Alcance inicial: Valle de Aburrá (Medellín, Envigado, Itagüí, Sabaneta, Bello). Ampliar después si sobra presupuesto.
- Estos portales cargan los listados desde JSON (APIs internas o `__NEXT_DATA__` embebido). Consumir ese JSON en lugar de parsear HTML. No asumir endpoints: verificarlos en el sitio real (pestaña Network) antes de codificar.
- **Por defecto `requests` + el JSON que trae el HTML.** FincaRaíz: `__NEXT_DATA__`, pagina con `/paginaN`. Ciencuadras: `<script id="result-state">` (Angular TransferState, comillas escapadas `&q;`); tiene WAF que bloquea peticiones sin User-Agent. Metrocuadrado: Next.js App Router, `"initialResults"` repartido en varios `self.__next_f.push`.
- **Ciencuadras y Metrocuadrado no se pueden paginar desde el HTML** (verificado 2026-10-12: cambiar la URL siempre devuelve los mismos anuncios). Sus APIs de paginación exigen credenciales: Ciencuadras `POST api-backend.ciencuadras.com/prod/search-results/v1` responde 401 sin token de sesión; Metrocuadrado usa una `apiKey` incrustada en la página. **Decisión: no usar ninguna** (saltarse autenticación o usar llaves ajenas va contra sus términos). Por eso Ciencuadras recorre los barrios del sitemap y Metrocuadrado toma solo el primer bloque.
- **Si un portal exige navegador**, solo ese adaptador se va a una Lambda con imagen de contenedor (ECR + Playwright). No construirlo hasta que haga falta.
- **Si un portal bloquea las IPs de AWS**, no evadirlo (nada de proxies residenciales ni rotación de IPs): reemplazarlo (p. ej. Espacio Urbano) o pedir permiso, y documentarlo.
- Revisar y documentar el `robots.txt` y los términos de cada portal (revisados 2026-10-12). FincaRaíz: `User-agent: *` solo bloquea admin/apps y búsquedas multi-ubicación (`/venta/*-y-*`, `/arriendo/*-y-*`); sin `Crawl-delay`. Ciencuadras: permite las búsquedas, prohíbe parámetros `?q=`, `?v=`, `?f=`, `?d=` y `/search/`. Metrocuadrado: permite `/<tipo>/<operacion>/<ciudad>/`, prohíbe `/detail/` y `/metrocuadrado-results/`. Términos de uso: pendiente leerlos.
- Una corrida diaria por portal, pausas entre peticiones, User-Agent identificable, concurrencia máxima 2.
- Cada portal es un módulo en `src/common/portales/` registrado en `PORTALES`. La interfaz está documentada en `portales/__init__.py`: `PAGINADO`, `listar_busquedas(descargar)`, `nombre_busqueda`, `url_pagina`, `total_paginas` (solo paginados), `extraer_anuncios` y `quitar_pii` (usa `common/pii.py`). `mapear_a_esquema_comun()` se agrega con ValidateAndClean. Agregar un portal no toca las Lambdas.
- Los fixtures de tests son páginas reales recortadas con la PII reemplazada por datos falsos (el repo es público).
- Topes (`custom.scraping` en `pipeline/serverless.yml`): `maxPages` (solo FincaRaíz; Medellín venta apartamentos tiene ~604 páginas) y `maxBusquedas` (por corrida y portal). Prueba: 2 y 10. Uso normal sugerido: 20 y 400 (Ciencuadras completa la vuelta de barrios en ~9 días).

## Modelo de datos (RDS PostgreSQL)

Un solo motor: RDS PostgreSQL. Se descartaron DynamoDB y MongoDB Atlas porque dos motores no se justifican para este volumen. Migraciones con **Alembic** en `backend/database/rds/` (`./database/rds/migrate.sh` en el contenedor de backend; `--downgrade [rev]` para revertir). `0001_esquema` crea esto, `0002_indices` los índices y `0003_vistas_mercado` las vistas materializadas:

- Extensión `pg_trgm` y función `distancia_m(lat1, lon1, lat2, lon2)` en metros (haversine, `IMMUTABLE`). Sin PostGIS por ahora (se evaluará con el catálogo oficial de barrios).
- `dim_tipo_inmueble(id, nombre UNIQUE)` con `apartamento`, `apartaestudio`, `casa`, `casa campestre` (los de `common/limpieza.py`).
- `dim_ubicacion(id, ciudad, barrio NOT NULL DEFAULT '', sector NOT NULL DEFAULT '', UNIQUE (ciudad, barrio))`.
- `dim_tiempo(id INTEGER yyyymmdd PK, fecha DATE UNIQUE, dia, mes, trimestre, anio, dia_semana)`, precargada 2026–2030.
- `edificios(id, latitud, longitud, ubicacion_id, direccion, creado_en)`; índice `(latitud, longitud)`.
- `inmuebles(id, edificio_id NULL, tipo_inmueble_id, operacion CHECK venta/arriendo, ubicacion_id, area_m2, habitaciones, banos, es_nuevo BOOLEAN NOT NULL, creado_en)`; índice `(edificio_id, operacion, tipo_inmueble_id)`.
- `anuncios_raw(id, portal, listing_id, operacion, inmueble_id, url, imagen_url, titulo, tipo_inmueble_id, ubicacion_id, precio BIGINT, administracion, area_m2, precio_m2, habitaciones, banos, garajes, estrato, latitud, longitud, coordenadas_aproximadas, direccion, direccion_normalizada, es_nuevo, publicado_en DATE, payload JSONB, first_seen DATE, last_seen DATE, scraped_at TIMESTAMPTZ)`, `UNIQUE (portal, listing_id, operacion)`; índices `(inmueble_id)` y GIN `gin_trgm_ops` sobre `direccion_normalizada`.
- `hecho_publicaciones(anuncio_id, fecha_id, inmueble_id, ubicacion_id, tipo_inmueble_id, operacion, portal, precio, area_m2, precio_m2)`, `PRIMARY KEY (anuncio_id, fecha_id)`; índice `(ubicacion_id, operacion, tipo_inmueble_id, fecha_id)` para la API.
- Rol `proptech_lectura` (NOLOGIN en la migración, sin contraseña en el repo; la contraseña sale del secreto `ReadOnlyCredentials` al aplicar) con `SELECT` sobre todo `public` y `ALTER DEFAULT PRIVILEGES`.
- **Optimizaciones de base de datos** (requisito del curso: al menos 2):
  1. **Índices** (`0002`): cada uno sirve a una consulta concreta (edificio cercano por caja lat/lon, candidatos por edificio parcial, buscador por zona/operación/tipo/precio, `last_seen`, GIN trigramas en dirección, hecho por zona y fecha).
  2. **Vistas materializadas** (`0003`) para el análisis de mercado: `mv_precio_m2_zona` (oferta vigente: anuncios vistos en los 30 días anteriores al último día cargado, un precio por inmueble; conteo, promedio, mediana, p25 y p75 por barrio/operación/tipo) y `mv_evolucion_mensual` (desde el hecho + `dim_tiempo`, un valor por inmueble y mes; mediana mensual por barrio). Cuentan inmuebles, no anuncios. Se refrescan con `REFRESH MATERIALIZED VIEW CONCURRENTLY` al final de cada batch (índice único en cada vista), así la API lee filas ya resumidas.
- Evaluar particionamiento por mes solo si el volumen lo justifica.

## Infraestructura (stacks de `infrastructure/`)

- **storage** ✅: bucket `RawListingsBucket` con versionado (versiones viejas expiran a los 30 días), cifrado AES256 y bloqueo de acceso público. Prefijos: `raw/` (bronce), `clean/` (plata), `rejected/`, `profiling/`. Publica nombre y ARN en SSM.
- **queue** ✅: `pages-to-scrape` (`VisibilityTimeout` 360, 6 veces el timeout de PageScraper) con su DLQ (retención 14 días, `maxReceiveCount: 3`), y las DLQ de destino `onFailure` `validate-and-clean-dlq` y `dedupe-and-persist-dlq`. Publica URL, ARN y nombre de cada cola y DLQ en SSM. (`listings-to-persist` se eliminó el 2026-10-25 al pasar a batch.)
- **rds** ✅: copiado de la referencia casi igual: `db.t4g.micro`, 20 GB gp2, Single-AZ, `PubliclyAccessible: true` en la VPC por defecto, `BackupRetentionPeriod: 1`, `DeletionPolicy: Delete`, secreto maestro generado por CloudFormation en Secrets Manager. Cambios: base `proptech`, usuario `proptech_admin`, `StorageEncrypted: true` (sin costo) y un segundo secreto `ReadOnlyCredentials` (usuario `proptech_lectura`). Publica en SSM los ARN y nombres de ambos secretos y el endpoint.
- **alerts** 🛠️ (construido 2026-11-08, falta desplegar): tópico SNS con suscripción de correo (hay que confirmarla desde el correo), alarmas de CloudWatch sobre las 3 DLQ y sobre la métrica `Errors` de ListingsFinder (no tiene DLQ; su nombre lo publica el stack `pipeline` en `/proptech-backend-pipeline/ListingsFinderLambdaName`), 3 alarmas de datos frescos (`<portal>-sin-anuncios`) sobre la métrica `AnunciosLimpios` que publica ProfileData (`PropTech/Calidad`, `Minimum` < 1 en 1 día, `TreatMissingData: breaching`: avisan si un portal trae 0 anuncios limpios o si ProfileData no corre; por eso `profiling` se despliega antes), y AWS Budget mensual de $20 (`custom.budget.amountUsd`; el de $1 de la referencia se dispararía siempre por RDS) con aviso al 80 % y 100 % real y 100 % proyectado. `IncludeCredit: false`: con créditos el gasto neto se ve en ~$0 y nunca avisaría. Subir a ~30 con la web en EC2. Se despliega al final.

## Costos y trampas a evitar

- RDS es el gasto principal (~$12–15/mes). Todo lo demás (Lambda, SQS, SNS, EventBridge, SSM estándar, CloudWatch básico, S3 y CloudFront a este volumen) cuesta casi nada.
- Lambdas fuera de la VPC y RDS público, como en la referencia. **Nunca meter Lambdas en una VPC que necesite salir a internet**, porque eso exige un NAT Gateway (~$32/mes).
- La IP pública de RDS cuesta ~$3.6/mes. Es aceptable y es el patrón del curso.
- Secrets Manager cuesta ~$0.40 por secreto al mes. Se usa igual que en la referencia.
- La web en EC2 suma ~$7–12/mes (instancia + IP pública). Con RDS, el total ronda $25/mes: alcanza para los 6 meses, pero vigilar el Budget.
- No usar Redshift, QuickSight, Glue ETL Jobs, Athena como capa principal, NAT Gateway, RDS Proxy, Multi-AZ ni Performance Insights.
- Glue Data Catalog es opcional (catálogo y linaje); no sirve para monitorear costos, para eso está AWS Budgets.

## Orden de despliegue

1. `infrastructure/serverless/storage`
2. `infrastructure/serverless/queue`
3. `infrastructure/serverless/rds`
4. Migraciones RDS con Alembic (las ejecuta el desarrollador)
5. `backend/serverless/layers`
6. `backend/serverless/pipeline`
7. `backend/serverless/api` y `backend/serverless/profiling`
8. `frontend/serverless/web` y luego `frontend/publish.sh`
9. `infrastructure/serverless/alerts` (al final, igual que en la referencia)

El borrado se hace en orden inverso con `serverless remove`.

## Estado actual del repo

El código del Sprint 1 (commits `a078dca` y `08a203b`: `scrape.py` con Playwright corriendo local, `upload.py`, `pipeline.py`, `checks.py`, `infra/main.tf` con Terraform, stubs en `src/inmobiliaria/`) se eliminó el 2026-10-12 porque violaba las reglas del curso. Queda en el historial de git. Las reglas de `checks.py` (campos obligatorios, precio < 1 M sospechoso) y el mapeo de `extraer_anuncio` (commit `a078dca`) sirven como base para `ValidateAndClean`.

Construido (2026-10-12), con tests (`npm test` en el contenedor de backend):

- Devcontainers y `.envs/` de `backend` e `infrastructure` (copiados de la referencia, `DEPLOY_APP=proptech`). Los `.env` locales están en `.gitignore`.
- `infrastructure/serverless/storage`, `queue` y `rds`.
- `backend/serverless/layers` (capas `Scraping`: `requests`; `Postgresql`: `psycopg2-binary`).
- `backend/serverless/pipeline`: ListingsFinder + PageScraper + ValidateAndClean + DedupeAndPersist con FincaRaíz, Ciencuadras y Metrocuadrado. Los tests de DedupeAndPersist necesitan psycopg2 (corren en el devcontainer, se saltan sin él).
- Tests en vivo contra los portales: `npm run test:vivo` (marca `vivo`, no corren con `npm test`).
- Pipeline desplegado en AWS (2026-10-26). Sin confirmar: si FincaRaíz bloquea las IPs de AWS (antes solo probado desde una IP de casa), si ya llegaron datos a RDS y si el stack `alerts` (construido 2026-11-08) ya se desplegó. Preguntar antes de afirmarlo.

Restos locales sin versionar: `.venv/`, `.env` (credenciales viejas de AWS Academy, ya vencidas) y `data/` (CSV del Sprint 1). Se pueden borrar.

### Pendientes de Sprint 1 que siguen vigentes

- Scripts de perfilamiento (`generador_dataset_inmuebles.py`, dataset sintético de 1.820 anuncios, 3 portales, semilla fija; `perfilamiento_inmuebles.py`, 5 dimensiones de calidad, DQS y EDA; resultados en `perfilamiento_resultados.json`). No están en este repo. Corrieron en local, lo que viola la regla del curso: convertirlos en una Lambda (`backend/serverless/profiling`) que lea de S3 o RDS y escriba resultados en `s3://.../profiling/`. ✅ Hecho (2026-11-08): `ProfileData` (`src/profile_data/`; fórmulas en `calidad.py`, sin AWS), diaria a las 7 a. m. Colombia (después de DedupeAndPersist), `{"fecha": "yyyy-mm-dd"}` a mano. Lee `clean/` y `rejected/` del día y RDS con el usuario de solo lectura; escribe `profiling/<fecha>.json` y publica en CloudWatch (`PropTech/Calidad`) `AnunciosLimpios` y `TasaRechazo` por portal y `DQS`. Dimensiones con datos reales: completitud = promedio del % lleno de 11 campos opcionales (barrio, estrato, habitaciones, baños, garajes, coordenadas exactas, dirección, título, foto, administración, fecha de publicación); validez = limpios ÷ (limpios + rechazados); exactitud = % de precio/m² no atípico (IQR × 3, `quantiles(method='inclusive')`, por operación); unicidad = inmuebles distintos ÷ anuncios del día (`hecho_publicaciones`); consistencia = % de edificios con varios anuncios que coinciden en el barrio. DQS = promedio ponderado (completitud 0,25, validez 0,25, exactitud 0,20, unicidad 0,15, consistencia 0,15, en `custom.calidad.pesosDqs`); si falta una dimensión su peso se reparte. Con los números del Sprint 1 esos pesos dan 86,8, no 87,1: los pesos originales no quedaron documentados, confirmarlos con David.
- Resultados del perfilamiento (dataset sintético): completitud 91,7%, unicidad 80,2% (19,78% de anuncios repetidos entre portales), validez 90,2%, consistencia 63,6%, exactitud 98,7%; DQS global 87,1/100. Los retos principales son la deduplicación entre portales y la normalización de texto.

## Backlog sugerido (en orden)

1. ~~Montar el monorepo y los devcontainers copiando la referencia; quitar el código viejo.~~ ✅
2. Stacks `storage` ✅, `queue` ✅ y `rds` ✅.
3. Migraciones con Alembic ✅ (esquema, índices y vistas de mercado; probadas contra Postgres 18 local). Sin confirmar si ya están aplicadas en RDS.
4. Capas `Scraping` ✅ y `Postgresql` ✅.
5. Stack `pipeline`: ListingsFinder + PageScraper con los 3 portales ✅. ValidateAndClean ✅. DedupeAndPersist ✅ (batch diario, SQL probado). Desplegado en AWS (2026-10-26).
6. Tests con `pytest` + `moto` por Lambda (fixtures con payloads reales de cada portal).
7. Stack `api` ✅ y la web ✅ (construidos y probados en local; falta desplegar).
8. Stack `alerts` 🛠️ (construido; falta desplegarlo y confirmar la suscripción de correo).
9. Lambda de perfilamiento sobre datos reales ✅ (construida 2026-11-08, falta desplegar); comparar el DQS real contra el sintético (pendiente: necesita la primera corrida en AWS).
10. Diagrama de arquitectura en `docs/` (con `diagrams`, como `docs/architecture.py` de la referencia) y READMEs por subproyecto con orden de despliegue y variables de entorno.
11. CI en GitHub Actions (formato, lint y tests) ✅ (2026-11-08).

## Ajustes pendientes al documento del Sprint 1

- La arquitectura ahora tiene 4 Lambdas de pipeline + QueryAPI, con colas SQS entre etapas. Ya no son "2 Lambdas enlazados directamente".
- Secrets Manager vuelve a la arquitectura (patrón del curso).
- "Comunidades/foros" se reemplaza por Ciencuadras.
- El presupuesto es el Free Plan con créditos, no "100% Free Tier" ni Learner Lab. Indicar el gasto estimado (~$15–20/mes, dominado por RDS).
- La capa analítica es RDS PostgreSQL (estrella), no Glue + Athena sobre S3.
- La deduplicación usa `pg_trgm` (índice GIN), no un índice hash exacto.
- Explicar la ponderación del DQS (87,1 no es el promedio simple de las 5 dimensiones, que da 84,9).
