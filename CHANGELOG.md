# Changelog

Todos los cambios importantes del proyecto se registran en este archivo.

El formato se basa en [Keep a Changelog](https://keepachangelog.com/es-ES/1.0.0/) y el proyecto sigue [Versionado Semántico](https://semver.org/lang/es/).

## [Sin publicar]

### Agregado

- CI en GitHub Actions (`.github/workflows/ci.yml`): en cada push a `main` y en cada pull request corre el formato (prettier, yapf, isort), pylint y los tests de `backend`, y el formato de `infrastructure` y `frontend`
- Comando `npm run lint` en `backend`
- `package-lock.json` de `frontend`
- Subproyecto `frontend`:
  - Devcontainer y contenedor `PropTechFrontend` (imagen `img-frontend`)
  - Stack `web`: EC2 `t4g.micro` con Amazon Linux 2023 y nginx instalado por UserData, IP elástica, security group solo con el puerto 80 (sin SSH, con Session Manager), bucket privado con la web y parámetros SSM
  - `publish.sh`: sube la web con la URL de la QueryAPI desde SSM y le pide al servidor que la baje por SSM Run Command
  - Web en HTML/CSS/JS sin framework: precio/m² por barrio, evolución mensual, comparador de 2 a 5 barrios y buscador agrupado por edificio, con modo oscuro
- Subproyecto `infrastructure`:
  - Stack `alerts`: tópico SNS con suscripción por correo (`ALERTS_EMAIL`), alarmas de CloudWatch sobre las DLQ `pages-to-scrape-dlq`, `validate-and-clean-dlq` y `dedupe-and-persist-dlq` y sobre la métrica `Errors` de ListingsFinder, y AWS Budget mensual de $20 que mide el gasto sin restar los créditos (`IncludeCredit: false`), con aviso al 80 % y al 100 % real y al 100 % proyectado
  - Alarmas de datos frescos `<portal>-sin-anuncios` (`alerts`): avisan por correo si un portal trae 0 anuncios limpios en el día o si ProfileData no corre (`TreatMissingData: breaching`)
- Subproyecto `backend`:
  - Parámetro SSM `ListingsFinderLambdaName`, que lee el stack `alerts` (`pipeline`)
  - Título generado cuando el portal no lo trae (Ciencuadras): "Apartamento en venta en Laureles" (`limpieza.py`)
  - QueryAPI: API Gateway REST con `/zonas/precio-m2`, `/zonas/{barrio}/evolucion`, `/comparar` (métricas y evolución de 2 a 5 barrios) y `/anuncios` (100 por página), con el usuario de solo lectura, SQL con parámetros, `statement_timeout` y URL publicada en SSM (`api`)
  - ProfileData: perfilamiento diario de calidad (7 a. m. Colombia) con completitud, validez, exactitud, unicidad, consistencia y DQS ponderado; informe en `profiling/<fecha>.json` y métricas `AnunciosLimpios`, `TasaRechazo` y `DQS` en CloudWatch (`profiling`)

### Corregido

- Avisos de pylint que hacían fallar el lint: línea de más de 80 caracteres, comparaciones `== []`, una `lambda` innecesaria y un nombre de test con mayúscula. En los handlers, `context` sin usar lleva `# pylint: disable=unused-argument`, como en la referencia
- prettier ya no revisa `tests/fixtures/` (páginas reales congeladas de los portales)

## [0.3.0] - 26/10/2026

Entrega del Sprint 2.

### Agregado

- Subproyecto `backend`:
  - Capa plata en S3: ValidateAndClean escribe cada página limpia en `clean/` con la misma ruta del bronce, incluso si queda vacía, para que reprocesar con reglas nuevas no deje anuncios limpios de una versión anterior (`pipeline`)
  - DedupeAndPersist como batch diario (EventBridge, 6 a. m. hora Colombia) que lee todo `clean/<portal>/<fecha>/`, con recarga manual de un día (`{"fecha": "yyyy-mm-dd"}`) y destino `onFailure` a `dedupe-and-persist-dlq` (`pipeline`)
  - Migraciones con Alembic en `backend/database/rds/` (`migrate.sh`, con `--downgrade`), en vez del yoyo de la referencia:
    - `0001_esquema`: modelo en estrella (`dim_tipo_inmueble`, `dim_ubicacion`, `dim_tiempo` precargada 2026–2030), `edificios`, `inmuebles`, `anuncios_raw` con el crudo en JSONB, `hecho_publicaciones` (un snapshot por anuncio y día), extensión `pg_trgm`, función `distancia_m` (haversine) y rol `proptech_lectura`
    - `0002_indices`: optimización 1, un índice por cada consulta del pipeline y de la API (edificio cercano, candidatos a deduplicar, buscador, `last_seen`, GIN de trigramas en la dirección, hecho por zona y fecha)
    - `0003_vistas_mercado`: optimización 2, vistas materializadas `mv_precio_m2_zona` y `mv_evolucion_mensual` (mediana, p25 y p75 por barrio, contando inmuebles y no anuncios), refrescadas con `REFRESH ... CONCURRENTLY` al final de cada batch
  - Benchmark de las dos optimizaciones (`backend/database/rds/benchmark/benchmark.py`), que compara la misma consulta antes y después con `EXPLAIN (ANALYZE, BUFFERS)`
- Documentación en `docs/`:
  - `ARQUITECTURA.md`: arquitectura, capas medallion, modelo de datos, costos y estado
  - `DESPLIEGUE.md`: tutorial de despliegue, verificación, reproceso y borrado
  - `BENCHMARK.md`: resultados del comparativo de optimizaciones
  - `GOBERNANZA.md`: catálogo, diccionario de datos, linaje, matriz RACI, reglas de calidad implementadas, privacidad y métricas de calidad
- `package-lock.json` de `backend` e `infrastructure`

### Cambiado

- La carga a RDS pasó de una cola SQS por anuncio a un batch diario desde la plata: S3 ya es el buffer durable y una sola conexión evita carreras y presión sobre el `db.t4g.micro`

### Eliminado

- Cola `listings-to-persist` y su DLQ (`queue`), que ya no hacen falta con la carga batch

### Corregido

- Driver `psycopg2` explícito en el `env.py` de Alembic

## [0.2.0] - 12/10/2026

Reconstrucción del proyecto en la nube, con Serverless Framework v4, siguiendo las convenciones del proyecto de referencia del curso.

### Agregado

- Monorepo con los subproyectos `backend` e `infrastructure`, cada uno con su devcontainer, `docker-compose.yml`, `entrypoint.sh` y `.envs/`
- Subproyecto `infrastructure`:
  - Bucket S3 de datos crudos con versionado (las versiones viejas expiran a los 30 días), cifrado AES256 y acceso público bloqueado (`storage`)
  - Cola `pages-to-scrape` con su DLQ, y DLQ de destino `onFailure` para ValidateAndClean (`queue`)
  - Instancia RDS PostgreSQL 18 `db.t4g.micro`, pública en la VPC por defecto, con almacenamiento cifrado y secretos `MasterCredentials` y `ReadOnlyCredentials` generados en Secrets Manager (`rds`)
- Subproyecto `backend`:
  - Utilidades comunes (`http`, `pii`, `fechas`, `postgres`) y capas de Lambda `Scraping` (`requests`) y `Postgresql` (`psycopg2-binary`) (`layers`)
  - Adaptadores de portales en `src/common/portales/` con una interfaz común: FincaRaíz (`__NEXT_DATA__`, paginado), Ciencuadras (`result-state`, búsquedas por barrio desde su sitemap) y Metrocuadrado (`initialResults` repartido en `self.__next_f`)
  - ListingsFinder: una regla diaria de EventBridge por portal, escalonadas una hora; cuenta las páginas de cada búsqueda y encola una por mensaje, con rotación diaria de búsquedas cuando hay más del tope (`pipeline`)
  - PageScraper: baja cada página, borra la PII del anunciante y guarda el bronce en `raw/` con una llave determinística (`pipeline`)
  - ValidateAndClean: esquema común para los 3 portales, catálogos de ciudades y tipos, normalización de barrios y direcciones, rangos de área y precio/m², y anuncios rechazados con sus motivos en `rejected/` (`pipeline`)
  - DedupeAndPersist: agrupación en edificios (a menos de 30 m), deduplicación conservadora entre portales y upsert idempotente en RDS (`pipeline`)
  - Un rol IAM por Lambda con mínimo privilegio (`pipeline/iam.yml`)
  - Tests con `pytest` + `moto` por Lambda y por portal, con fixtures de páginas reales y la PII reemplazada por datos falsos, más tests en vivo contra los portales (`npm run test:vivo`)

### Eliminado

- Código del Sprint 1 que violaba las reglas del curso: scraping con Playwright corriendo en local, carga a S3 desde el PC e infraestructura con Terraform. Sigue en el historial de git

### Corregido

- PII que quedaba en el bronce: `contactPhone` de Ciencuadras y el nombre del anunciante anidado en `data.mnombrevisitor` de Metrocuadrado

## [0.1.0] - 31/08/2026

Entrega del Sprint 1.

### Agregado

- Extracción de anuncios de FincaRaíz
- Carga de los datos extraídos a S3
