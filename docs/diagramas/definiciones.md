# Diagramas: strategy_deploy_k8s

Diseño para validar. La página interactiva está en `../estrategia-deploy-k8s.html` (ábrela con doble clic, funciona sin internet).

El enfoque anterior tenía dos estrategias: `strategy_deploy_k8s_deployment` (solo Deployment) y `strategy_deploy_k8s_configmap` (solo ConfigMap). Se conservan documentadas. La estrategia que se implementa es una sola, `strategy_deploy_k8s`, y cubre los tres escenarios: solo ConfigMap, solo Deployment, y ConfigMap más Deployment.

El rol, sus roles atómicos y dos ejemplos ejecutables están en la carpeta [ansible-platform](../../ansible-platform/explicacion.html).

## Cómo detecta el tipo de manifiesto

No hace falta una variable que diga "esto es un Deployment" o "esto es un ConfigMap".

El CI publica por separado la imagen en el registro de contenedores y el `tar.gz` de manifiestos en un repositorio generic de Artifactory. `file_ops.download` baja el paquete, verifica el SHA-256 y lo descomprime. Ansible nunca descarga la imagen: la referencia vive en el `deployment.yml`, con el tag que fijó el CI, y OpenShift la baja del registro.

Después, `k8s_ops.classify` lista todos los YAML, lee el campo `kind` de cada documento (también si un archivo trae varios separados por `---`) y los agrupa por namespace y por kind (config, service, workload, route). Los kinds permitidos son Secret, ConfigMap, Service, Deployment, StatefulSet, HorizontalPodAutoscaler y Route. Si el kind falta o no está permitido, el job falla ahí, antes de tocar el clúster. `k8s_manifest_kinds` (obligatoria) declara qué debe traer el paquete: si un tipo declarado falta o está fuera del catálogo, falla; si el paquete trae un tipo permitido no declarado, avisa y lo aplica.

El orden de apply lo fija `classify`, no el orden de los archivos: Secret y ConfigMap, luego Service, después Deployment o StatefulSet, y al final Route, dentro de cada namespace. El rescue recorre esa lista al revés.

`k8s_restart_after_config` (por defecto `false`) solo importa cuando viene solo ConfigMap: si está en `true`, se reinicia el Deployment ya existente. Cuando viene un Deployment, el flag se ignora.

`namespace` en el JSON es el valor por defecto. Si un YAML trae su propio `metadata.namespace`, ese manda.

## JSON del Job Template

Obligatorios: `target`, `app_name`, `namespace`, `artifact_url`, `artifact_sha256` y `k8s_manifest_kinds`. Opcionales: `k8s_restart_after_config` y `strategy_deploy_k8s_restart_targets`. Las credenciales no van en el JSON. El playbook mínimo no declara `vars:`: las extra_vars (máxima precedencia) llegan con el mismo nombre de la variable.

Entre escenarios cambian los tipos declarados en `k8s_manifest_kinds` y, en solo ConfigMap, el flag de reinicio. El contenido del paquete lo arma el CI.

## Pasos de la estrategia

**Preparación:** 1. `secrets_ops.read` (adaptador del gestor de secretos (p. ej. CyberArk), NUEVO). 2. `k8s_ops.connect` (clúster y permisos en todos los namespaces). 3. `deploy_record.start`.

**block:** 4. `file_ops.download`. 5. `k8s_ops.classify` NUEVO. 6. `template_ops.render`. 7. `k8s_ops.info`. 8. `k8s_ops.apply`. 9. `k8s_ops.rollout_restart` NUEVO (solo ConfigMap sin Deployment y flag true). 10. `k8s_ops.rollout_status` (si hubo Deployment o restart).

**rescue:** 11. orden inverso (`rollback` del Deployment; `apply` del estado guardado para el resto).

**always:** 12. `deploy_record.finish`.

Escenarios: solo Deployment → 8 y 10; solo ConfigMap → 8, 9 si el flag, 10; ambos → 8 (config primero) y 10, sin restart.

## Varios microservicios

La misma estrategia puede aplicar manifiestos de varios microservicios y de varios namespaces en un job coordinado. Si son independientes, es mejor un job por microservicio.
