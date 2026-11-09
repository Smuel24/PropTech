# PropTech

Plataforma de analítica inmobiliaria para el Valle de Aburrá. Recolecta cada día los anuncios de vivienda en venta y arriendo de **FincaRaíz**, **Ciencuadras** y **Metrocuadrado**, los limpia, detecta el mismo inmueble publicado en varios portales y calcula el precio por m² por barrio y su evolución en el tiempo. Está pensada para compradores y arrendatarios particulares que quieren saber si un precio es razonable.

Todo corre en AWS y se despliega como infraestructura como código con Serverless Framework v4. No hay nada que se ejecute en el PC.

Proyecto de la materia SI4002, Universidad EAFIT.

| Integrante | Rol |
|---|---|
| Samuel Molina Echeverri | Arquitecto de Datos / Pipelines |
| David Felipe Rios | Gobernanza y Calidad de Datos / DataOps |

---

## Cómo funciona

```
EventBridge (1 regla diaria por portal)
  -> ListingsFinder         cuenta las páginas de cada búsqueda
  -> SQS pages-to-scrape    un mensaje por página (+ DLQ)
  -> PageScraper            baja la página y borra los datos del anunciante
  -> S3 raw/                BRONCE: la página tal como llegó, sin PII
  -> ValidateAndClean       esquema común, catálogos, rangos de precio y área
  -> S3 clean/ y rejected/  PLATA: anuncios limpios; rechazados con su motivo
  -> DedupeAndPersist       batch diario, 6 a. m.: edificios, deduplicación, upsert
  -> RDS PostgreSQL         ORO: modelo en estrella + crudo en JSONB + vistas de mercado
```

Cada Lambda hace un trabajo corto y deja el resto en una cola o en S3. Así ninguna ejecución se acerca al límite de 15 minutos de Lambda, y lo que falla queda en una DLQ en vez de perderse. Los detalles están en [`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md).

**Optimizaciones de base de datos:** índices pensados para cada consulta (migración `0002`) y vistas materializadas de precio/m² por zona y de evolución mensual (migración `0003`). La comparación antes y después está en [`docs/BENCHMARK.md`](docs/BENCHMARK.md).

---

## Estructura del repositorio

```
backend/
  serverless/
    layers/              capas de Lambda: Scraping (requests) y Postgresql (psycopg2)
    pipeline/            las 4 Lambdas del pipeline, sus horarios y sus roles IAM
  src/
    common/              limpieza, PII, HTTP, fechas, conexión a Postgres
    common/portales/     un adaptador por portal (agregar uno no toca las Lambdas)
    listings_finder/  page_scraper/  validate_and_clean/  dedupe_and_persist/
  database/rds/          migraciones con Alembic y benchmark
  tests/                 pytest + moto, con páginas reales de cada portal sin PII
infrastructure/
  serverless/
    storage/             bucket S3 (bronce, plata, rechazados)
    queue/               colas SQS y DLQ
    rds/                 PostgreSQL 18 y secretos en Secrets Manager
docs/                    arquitectura, despliegue, benchmark y gobernanza
```

Cada subproyecto (`backend`, `infrastructure`) tiene su propio devcontainer con las herramientas instaladas: Serverless, AWS CLI y Python 3.13.

---

## Documentación

| Documento | Contenido |
|---|---|
| [`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md) | Arquitectura, capas medallion, modelo de datos, costos y estado del proyecto |
| [`docs/DESPLIEGUE.md`](docs/DESPLIEGUE.md) | Paso a paso para desplegar, verificar, reprocesar y borrar todo |
| [`docs/BENCHMARK.md`](docs/BENCHMARK.md) | Misma consulta antes y después de cada optimización, con tiempos y planes de ejecución |
| [`docs/GOBERNANZA.md`](docs/GOBERNANZA.md) | Catálogo, diccionario de datos, linaje, matriz RACI y reglas de calidad |
| [`CHANGELOG.md`](CHANGELOG.md) | Cambios por versión |

---

## Inicio rápido

1. Abrir `infrastructure/` y `backend/` en sus devcontainers y llenar los `.envs/` (credenciales de AWS, `SERVERLESS_ACCESS_KEY`, `DEVELOPER`, VPC por defecto).
2. Desplegar en este orden: `storage` → `queue` → `rds` → migraciones → `layers` → `pipeline`.
3. Antes de subir cambios, en el contenedor de backend:

   ```
   npm run format:check   # formato (prettier, yapf, isort)
   npm run lint           # pylint
   npm test               # pytest
   ```

   La CI de GitHub Actions (`.github/workflows/ci.yml`) corre lo mismo en cada push a `main` y en cada pull request.

El detalle de cada paso, con los comandos exactos, está en [`docs/DESPLIEGUE.md`](docs/DESPLIEGUE.md).

---

## Estado

Sprint 2: la captura, la limpieza y el almacenamiento están construidos, desplegados y corriendo a diario. Para el Sprint Final ya están construidos y probados en local el consumo de datos (QueryAPI y la web en EC2 con nginx) y las alarmas con el Budget; falta desplegarlos. De DataOps ya están la CI (GitHub Actions) y el perfilamiento diario de calidad con alarmas de datos frescos; falta desplegarlo y comparar el DQS real contra el del Sprint 1.
