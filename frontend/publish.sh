#!/bin/bash
# Publica la web: escribe config.js con la URL de la QueryAPI (de SSM), sube
# frontend/src al bucket de la web y le pide al servidor, por SSM Run Command,
# que baje la versión nueva. Se corre en el contenedor PropTechFrontend
# después de desplegar los stacks api y web, y cada vez que cambie src/.
set -euo pipefail

HOME_PATH=$(dirname "$(readlink -f "$0")")
REGION=us-east-1

parametro() {
  aws ssm get-parameter --region "$REGION" --name "$1" \
    --query Parameter.Value --output text
}

API_URL=$(parametro "/$DEPLOY_APP-backend-api/QueryApiUrl")
BUCKET=$(parametro "/$DEPLOY_APP-frontend-web/WebAssetsBucketName")
INSTANCIA=$(parametro "/$DEPLOY_APP-frontend-web/WebServerInstanceId")
WEB_URL=$(parametro "/$DEPLOY_APP-frontend-web/WebUrl")

# Copia temporal: config.js de src/ (vacío) se reemplaza solo en lo que se
# sube, sin tocar el repo.
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
cp -r "$HOME_PATH/src/." "$TMP/"
printf "window.APP_CONFIG = { apiUrl: '%s' }\n" "$API_URL" > "$TMP/config.js"

# nginx deja CSS y JS 5 minutos en la caché del navegador. Con ?v=<versión>
# cada publicación cambia la URL y el navegador baja el archivo nuevo en vez
# de mezclar HTML nuevo con JS viejo.
VERSION=$(date +%Y%m%d%H%M%S)
sed -i -E "s/(src|href)=\"([a-z]+\.(js|css))\"/\1=\"\2?v=$VERSION\"/g" \
  "$TMP/index.html"

echo "Subiendo la web a s3://$BUCKET/"
aws s3 sync "$TMP/" "s3://$BUCKET/" --delete --region "$REGION"

echo "Pidiéndole al servidor $INSTANCIA que baje la versión nueva"
COMANDO=$(aws ssm send-command --region "$REGION" \
  --instance-ids "$INSTANCIA" \
  --document-name AWS-RunShellScript \
  --comment 'Publicar la web de PropTech' \
  --parameters 'commands=["/usr/local/bin/proptech-sync"]' \
  --query Command.CommandId --output text)

# Espera a que termine; si falla, muestra el error del servidor.
if ! aws ssm wait command-executed --region "$REGION" \
  --command-id "$COMANDO" --instance-id "$INSTANCIA"; then
  aws ssm get-command-invocation --region "$REGION" \
    --command-id "$COMANDO" --instance-id "$INSTANCIA" \
    --query '[Status, StandardErrorContent]' --output text
  exit 1
fi

echo "Listo: $WEB_URL"
