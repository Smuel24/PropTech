# Tutorial de despliegue

Esta guía despliega PropTech desde cero en una cuenta de AWS. Todo se hace desde los **devcontainers** (Docker): ahí vienen instalados Serverless Framework, la CLI de AWS, Python 3.13 y Alembic. En el PC solo se necesita Docker.

> En los bloques de código, **PowerShell** son comandos que van en Windows y **bash** son comandos que van dentro de un contenedor. Los `&&` y los `cd /app/...` no funcionan en PowerShell.

---

## 1. Requisitos

| Qué | Para qué |
|---|---|
| [Docker Desktop](https://www.docker.com/products/docker-desktop/) encendido (*Engine running*) | Los contenedores de desarrollo |
| VS Code + extensión **Dev Containers** (opcional) | Abrir los contenedores desde el editor |
| Cuenta de AWS | Desplegar |
| Cuenta en [app.serverless.com](https://app.serverless.com) | La licencia del CLI de Serverless v4 |
| Git | Clonar el repo |

```powershell
git clone https://github.com/Smuel24/PropTech.git
cd PropTech
```

---

## 2. Credenciales

### 2.1 Usuario de IAM para desplegar

No uses llaves de la cuenta root.

1. En la consola de AWS ve a **IAM → Users → Create user**, con el nombre `proptech-dev`.
2. En **Permissions**, escoge **Attach policies directly** y marca **AdministratorAccess**.
3. Abre el usuario y ve a **Security credentials → Create access key → Command Line Interface (CLI)**.
4. Descarga el `.csv`: la llave secreta solo se muestra una vez.

### 2.2 Llave de Serverless

En [app.serverless.com](https://app.serverless.com), ve a **Settings → Access Keys → Create**.

### 2.3 Archivos de entorno

Están en `.gitignore` y **nunca se suben**. Hay tres carpetas `.envs/`:

| Archivo | Variables |
|---|---|
| `.envs/aws.env` (raíz, lo usan los dos contenedores) | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION=us-east-1`, `AWS_DEFAULT_OUTPUT=json` |
| `.envs/sls.env` (raíz) | `SERVERLESS_ACCESS_KEY` |
| `infrastructure/.envs/config.env` | `DEVELOPER`, `DEFAULT_VPC_ID`, `DEFAULT_VPC_SUBNET_IDS` y `ALERTS_EMAIL` (el correo que recibe las alarmas y el aviso del Budget) |
| `backend/.envs/config.env` | `DEVELOPER` |

- **`DEVELOPER`** es tu correo sin el dominio (por ejemplo `samumoe2401`). Se agrega a los nombres de los recursos para que dos desarrolladores no choquen. **Máximo 10 caracteres**: va en el nombre del bucket de despliegue (`us-east-1.cfn.<servicio>.proptech.dev.<DEVELOPER>.deploys`) y AWS no acepta nombres de bucket de más de 63. Si tu correo es más largo, usa una versión corta (por ejemplo `davidfra`).
- **`DEFAULT_VPC_ID`** está en **VPC → Your VPCs**: es la que dice *Default VPC = Yes*, en `us-east-1`.
- **`DEFAULT_VPC_SUBNET_IDS`** son al menos 2 subnets de esa VPC, separadas por coma y sin espacios. Usa las de `us-east-1a`, `1b` o `1c`, porque la `1e` no ofrece muchos tipos de instancia.

Las llaves van **sin comillas ni espacios**: `AWS_ACCESS_KEY_ID=AKIA...` (20 caracteres). La secreta tiene 40.

---

## 3. Levantar los contenedores

Desde la raíz del repo, en PowerShell:

```powershell
# Infraestructura
docker compose -f infrastructure/.docker/docker-compose.yml up -d --build
docker exec -it PropTechInfrastructure bash -c ".docker/entrypoint.sh"

# Backend: instala además las dependencias de las capas (requests, psycopg2)
docker compose -f backend/.docker/docker-compose.yml up -d --build
docker exec -it PropTechBackend bash -c ".docker/entrypoint.sh"

# Web: reutiliza infrastructure/.envs/config.env (DEVELOPER y la VPC)
docker compose -f frontend/.docker/docker-compose.yml up -d --build
docker exec -it PropTechFrontend bash -c ".docker/entrypoint.sh"
```

Para entrar a un contenedor:

```powershell
docker exec -it PropTechInfrastructure bash
docker exec -it PropTechBackend bash
docker exec -it PropTechFrontend bash
```

Si usas VS Code, también puedes hacer `Ctrl+Shift+P` → **Dev Containers: Reopen in Container** y escoger el contenedor.

Las variables de `.envs/` se leen **solo cuando arranca el contenedor**. Si las cambias, recréalo con `docker compose ... up -d --force-recreate`.

Comprueba que las llaves funcionan:

```bash
aws sts get-caller-identity     # debe decir ...:user/proptech-dev
```

---

## 4. Desplegar (en este orden)

Cada stack lee de SSM lo que publican los anteriores, así que **el orden importa**.

### 4.1 Infraestructura, en el contenedor `PropTechInfrastructure`

```bash
cd /app/infrastructure/serverless/storage && serverless deploy
cd /app/infrastructure/serverless/queue   && serverless deploy
cd /app/infrastructure/serverless/rds     && serverless deploy   # 10–15 min
```

> ⚠️ Desde que se despliega RDS, empieza a cobrar unos $15–18 al mes.

### 4.2 Backend, en el contenedor `PropTechBackend`

```bash
cd /app/backend/serverless/layers   && serverless deploy
cd /app/backend/serverless/pipeline && serverless deploy
cd /app/backend/serverless/api      && serverless deploy   # QueryAPI
cd /app/backend/serverless/profiling && serverless deploy  # perfilamiento de calidad (antes que alerts)
```

Las dos advertencias del Safeguard `no-wild-iam-role-statements` vienen de un permiso que Serverless genera solo para el evento S3 con `existing: true`. Son esperadas.

### 4.3 Migraciones de la base, en el contenedor `PropTechBackend`

```bash
cd /app/backend && ./database/rds/migrate.sh
```

Al final debe mostrar:

```
0003 (head)
Rol proptech_lectura: login activado.
```

Volver a correrlo es seguro, porque solo aplica lo pendiente. Para revertir:

```bash
./database/rds/migrate.sh --downgrade        # revierte todo
./database/rds/migrate.sh --downgrade 0002   # deja la base en la 0002
```

### 4.4 Web, en el contenedor `PropTechFrontend`

Crea el bucket de la web, el servidor EC2 (Amazon Linux 2023 + nginx), su IP fija y el firewall (solo el puerto 80). Va después de `api`, porque la web necesita la URL de la QueryAPI.

```bash
cd /app/frontend/serverless/web && serverless deploy
```

El servidor tarda unos 3 minutos en instalar nginx después de que termina el deploy. Luego se sube la web, y se repite cada vez que cambie `frontend/src/`:

```bash
cd /app/frontend && ./publish.sh    # al final imprime la URL
```

`publish.sh` escribe `config.js` con la URL de la API (de SSM), sube `src/` al bucket y le pide al servidor, por SSM Run Command, que baje la versión nueva. Agrega `?v=<fecha>` a los CSS y JS para que el navegador no mezcle archivos viejos y nuevos.

Verificar:

```bash
WEB=$(aws ssm get-parameter --name /proptech-frontend-web/WebUrl --query Parameter.Value --output text)
curl "$WEB/salud"     # ok
curl -I "$WEB/"       # 200, con Content-Security-Policy y sin versión de nginx
```

Para entrar a la consola del servidor no hay SSH (el puerto 22 está cerrado): **EC2 → la instancia → Connect → Session Manager**. Ahí, `sudo tail /var/log/cloud-init-output.log` muestra cómo corrió la instalación y `sudo tail /var/log/nginx/access.log` las visitas.

> ⚠️ El EC2 suma unos $10 al mes (instancia ~$6, IP ~$3,60, disco ~$0,60). Solo HTTP: el certificado HTTPS (Let's Encrypt) exige un dominio.
>
> Si AWS publica una AMI nueva de Amazon Linux, el siguiente `serverless deploy` **reemplaza** la instancia (la IP fija pasa a la nueva). Después hay que correr `./publish.sh` otra vez.

### 4.5 Alertas, en el contenedor `PropTechInfrastructure` (al final)

Va de último porque lee de SSM los nombres de las DLQ (stack `queue`) y de ListingsFinder (stack `pipeline`), y porque sus alarmas de **datos frescos** (`<portal>-sin-anuncios`) esperan la métrica que publica ProfileData (stack `profiling`) cada día a las 7 a. m.: si un portal trae 0 anuncios limpios, o si ProfileData no corre, llega un correo. El día en que se despliegan pueden sonar una vez, hasta que ProfileData corra por primera vez; para no esperar, se puede correr a mano:

```bash
aws lambda invoke --function-name proptech-backend-profiling-ProfileData /dev/stdout
aws s3 cp s3://$(aws ssm get-parameter --name /proptech-storage/RawListingsBucketName --query Parameter.Value --output text)/profiling/$(TZ=America/Bogota date +%F).json -   # el informe del día
```

```bash
cd /app/infrastructure/serverless/alerts && serverless deploy
```

AWS envía a `ALERTS_EMAIL` un correo *"AWS Notification - Subscription Confirmation"*. **Hay que hacer clic en *Confirm subscription***: mientras tanto la suscripción queda en `PendingConfirmation` y no llega ninguna alarma. Revisar también el spam.

Crea:

| Alarma | Salta cuando |
|---|---|
| `pages-to-scrape-dlq-messages` | Una página falló 3 veces en PageScraper (bloqueo o cambio del sitio) |
| `validate-and-clean-dlq-messages` | Un objeto de `raw/` no se pudo limpiar tras 2 reintentos |
| `dedupe-and-persist-dlq-messages` | Falló la carga diaria a RDS |
| `listings-finder-errors` | Falló alguna búsqueda de ListingsFinder (no tiene DLQ, solo la métrica `Errors`) |
| Budget `cost-budget` | El gasto del mes pasa el 80 % o el 100 % de $20, o AWS proyecta que lo va a pasar |

El Budget mide el gasto **sin restar los créditos** (`IncludeCredit: false`): con créditos, el gasto neto se vería en ~$0 y nunca avisaría. Cuando se despliegue la web en EC2, subir `custom.budget.amountUsd` a ~30.

Para probar que el correo llega, forzar una alarma (vuelve sola a `OK` en el siguiente periodo de 5 minutos):

```bash
aws cloudwatch set-alarm-state --alarm-name proptech-alerts-dedupe-and-persist-dlq-messages-dev \
  --state-value ALARM --state-reason "Prueba del correo de alertas"
```

---

## 5. Verificar que funciona

Todo esto va en el contenedor `PropTechBackend`.

### 5.1 Correr el scraping a mano (sin esperar al horario)

```bash
for p in fincaraiz ciencuadras metrocuadrado; do
  aws lambda invoke --function-name proptech-backend-pipeline-ListingsFinder \
    --cli-binary-format raw-in-base64-out --cli-read-timeout 300 \
    --payload "{\"portal\":\"$p\"}" /tmp/$p.json && cat /tmp/$p.json; echo
done
```

Unos minutos después revisa el bucket. Debe haber archivos en `raw/` (bronce), `clean/` (plata) y quizá en `rejected/`:

```bash
B=proptech-listings-raw-dev-$DEVELOPER
aws s3 ls s3://$B/ --recursive | awk '{print $4}' | cut -d/ -f1,2 | sort | uniq -c
```

### 5.2 Cargar a RDS

El batch corre solo a las 6 a. m. Para cargar un día a mano:

```bash
aws lambda invoke --function-name proptech-backend-pipeline-DedupeAndPersist \
  --cli-binary-format raw-in-base64-out --cli-read-timeout 900 \
  --payload '{"fecha":"2026-10-25"}' /tmp/out.json && cat /tmp/out.json
```

Debe responder algo como `{"fecha": "2026-10-25", "paginas": 40, "guardados": 1081}`. Recargar el mismo día **no duplica**.

### 5.3 Revisar las colas de error (DLQ)

Todas deberían estar en 0:

```bash
for q in pages-to-scrape-dlq validate-and-clean-dlq dedupe-and-persist-dlq; do
  echo -n "$q: "
  aws sqs get-queue-attributes --attribute-names ApproximateNumberOfMessages \
    --queue-url "$(aws sqs get-queue-url --queue-name proptech-$q-dev-$DEVELOPER --query QueueUrl --output text)" \
    --query Attributes.ApproximateNumberOfMessages --output text
done
```

### 5.4 Probar la QueryAPI

La URL queda publicada en SSM. Las respuestas salen vacías hasta que DedupeAndPersist haya cargado datos.

```bash
URL=$(aws ssm get-parameter --name /proptech-backend-api/QueryApiUrl --query Parameter.Value --output text)
curl "$URL/zonas/precio-m2?ciudad=Medellin&operacion=venta&tipo=apartamento"
curl "$URL/zonas/Laureles/evolucion?ciudad=Medellin&operacion=venta"
curl "$URL/comparar?ciudad=Medellin&barrios=Laureles,El%20Poblado&operacion=venta"
curl "$URL/anuncios?ciudad=Medellin&operacion=venta&precio_max=500000000&page=1"
curl -i "$URL/zonas/precio-m2?ciudad=Rionegro&operacion=venta"   # 400: ciudad fuera de alcance
```

### 5.5 Logs

```bash
aws logs tail /aws/lambda/proptech-backend-pipeline-PageScraper --since 30m
aws logs tail /aws/lambda/proptech-backend-pipeline-DedupeAndPersist --since 30m
aws logs tail /aws/lambda/proptech-backend-api-QueryAPI --since 30m
```

---

## 6. Horario automático

| Hora (Colombia) | Qué corre |
|---|---|
| 2:00 a. m. | ListingsFinder de FincaRaíz |
| 3:00 a. m. | ListingsFinder de Ciencuadras |
| 4:00 a. m. | ListingsFinder de Metrocuadrado |
| 6:00 a. m. | DedupeAndPersist: carga el día en RDS y refresca las vistas de mercado |

### Subir los topes de scraping

En `backend/serverless/pipeline/serverless.yml`, en `custom.scraping`:

| | Prueba | Uso normal |
|---|---|---|
| `maxPages` (solo FincaRaíz) | 2 | 20 |
| `maxBusquedas` (por portal y corrida) | 10 | 400 |

Después de cambiarlos, redespliega el pipeline.

---

## 7. Reprocesar

| Quiero… | Cómo |
|---|---|
| Volver a limpiar todo el bronce (por ejemplo, después de cambiar `limpieza.py` y redesplegar) | `aws s3 cp s3://$B/raw/ s3://$B/raw/ --recursive --metadata-directive REPLACE`. Al copiar cada archivo sobre sí mismo se dispara de nuevo ValidateAndClean. |
| Recargar un día en RDS | Invocar DedupeAndPersist con `{"fecha": "yyyy-mm-dd"}` (sección 5.2) |
| Reintentar un fallo que quedó en una DLQ | Revisar el log, corregir y volver a correr el paso correspondiente. Los datos siguen en S3. |

---

## 8. Borrar todo

Se borra en **orden inverso** con `serverless remove`:

```bash
# PropTechInfrastructure
cd /app/infrastructure/serverless/alerts && serverless remove
# PropTechFrontend (antes, vaciar el bucket proptech-web-assets-* desde la consola de S3)
cd /app/frontend/serverless/web && serverless remove
# PropTechBackend
cd /app/backend/serverless/profiling && serverless remove
cd /app/backend/serverless/api      && serverless remove
cd /app/backend/serverless/pipeline && serverless remove
cd /app/backend/serverless/layers   && serverless remove
# PropTechInfrastructure
cd /app/infrastructure/serverless/rds     && serverless remove
cd /app/infrastructure/serverless/queue   && serverless remove
cd /app/infrastructure/serverless/storage && serverless remove
```

El bucket tiene versionado: CloudFormation no lo borra si tiene contenido. Antes de quitar `storage`, vacíalo (incluidas las versiones) desde la consola de S3 con **Empty**.

---

## 9. Problemas frecuentes

| Error | Causa | Solución |
|---|---|---|
| `El token '&&' no es un separador de instrucciones válido` | Corriste un comando de bash en PowerShell | Entra antes al contenedor con `docker exec -it ... bash` |
| `... is not authorized to perform: s3:CreateBucket` / `cloudformation:DescribeStacks` | El usuario de IAM no tiene permisos | Asígnale **AdministratorAccess** en IAM → Users → Permissions |
| `Export with name sls-storage-dev-ServerlessDeploymentBucketName is already exported by stack ...` | En la cuenta hay otro proyecto con servicios de los mismos nombres (por ejemplo, el del curso) | Borra los stacks del otro proyecto o renombra las exportaciones |
| `Configuration error at 'provider.deploymentBucket.name': must NOT have more than 63 characters` | `DEVELOPER` demasiado largo | Usa uno de 10 caracteres o menos en `.envs/config.env` y recrea el contenedor |
| `Cannot resolve '${ssm:/proptech-.../...}'` | Te saltaste un stack anterior | Respeta el orden de la sección 4 |
| `ModuleNotFoundError: No module named 'psycopg'` en las migraciones | Versión vieja de `env.py` (SQLAlchemy 2.1 usa psycopg 3 por defecto) | Actualiza el repo: `env.py` usa `postgresql+psycopg2` |
| `alembic: command not found` | La imagen de backend es anterior a Alembic | `docker compose -f backend/.docker/docker-compose.yml up -d --build --force-recreate` y luego `entrypoint.sh` |
| Las vistas `mv_*` están vacías después de cargar | La Lambda desplegada es una versión anterior al refresco de las vistas | Redespliega el pipeline y recarga el día |
| No llegan archivos a `raw/` | El portal cambió su HTML o bloqueó la petición | Revisa el log de PageScraper y la DLQ `pages-to-scrape-dlq` |
