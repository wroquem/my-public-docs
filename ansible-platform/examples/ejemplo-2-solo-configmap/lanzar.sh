#!/usr/bin/env bash
# Lanza el Job Template por la API de AAP con las extra_vars de extra_vars.json.
# Variables de entorno (no se guardan en ningún archivo):
#   AAP_URL         URL base de AAP, por ejemplo https://aap.example.com
#   AAP_TOKEN       token de acceso a AAP con permiso de ejecución sobre el Job Template
#   JOB_TEMPLATE_ID id numérico del Job Template (GET /api/v2/job_templates/?name=...)
#   AAP_API_PREFIX  opcional; por defecto /api/v2. En AAP 2.5 o posterior, que atiende por el
#                   gateway, use /api/controller/v2.
# El Job Template debe tener activada la opción "Preguntar al ejecutar" en Variables; si no, AAP
# ignora las extra_vars del lanzamiento.
set -euo pipefail
aqui="$(cd "$(dirname "$0")" && pwd)"
: "${AAP_URL:?defina AAP_URL}" "${AAP_TOKEN:?defina AAP_TOKEN}" "${JOB_TEMPLATE_ID:?defina JOB_TEMPLATE_ID}"

curl --silent --show-error --fail \
  --request POST \
  --header "Authorization: Bearer ${AAP_TOKEN}" \
  --header "Content-Type: application/json" \
  --data "{\"extra_vars\": $(cat "${aqui}/extra_vars.json")}" \
  "${AAP_URL}${AAP_API_PREFIX:-/api/v2}/job_templates/${JOB_TEMPLATE_ID}/launch/"
