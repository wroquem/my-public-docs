# ansible-platform: despliegue en Kubernetes y OpenShift con strategy_deploy_k8s

Carpeta autocontenida con todo lo necesario para desplegar un paquete de manifiestos en un clúster Kubernetes u OpenShift con el rol de estrategia `strategy_deploy_k8s`, lanzado como Job Template de Ansible Automation Platform (AAP). Los valores son ejemplos genéricos y no hay secretos.

Para una explicación visual de punta a punta, con diagramas ampliables y los dos ejemplos, abre [`explicacion.html`](explicacion.html) con doble clic: funciona sin internet.

## Qué contiene

```text
ansible-platform/
├── deploy_k8s.yml                  Playbook mínimo: name, hosts y roles
├── ansible.cfg                     Configuración de Ansible (roles_path, inventario por defecto)
├── .ansible-lint, .yamllint        Reglas de calidad (perfil production)
├── inventories/dev/
│   ├── hosts.yml                   Inventario: un host por clúster y namespace de destino
│   ├── group_vars/k8s_api.yml      Valores comunes a todos los destinos
│   └── host_vars/ocp-dev-demo.yml  Valores propios del destino
├── roles/                          La estrategia y los roles atómicos que usa
│   ├── strategy_deploy_k8s/        Estrategia: orquesta y revierte
│   ├── k8s_ops/                    Conexión, clasificación, permisos, apply, restart, rollout, rollback
│   ├── file_ops/                   Crear carpetas, descargar con checksum, borrar, buscar archivos
│   ├── archive_ops/                Extraer el tar.gz
│   ├── template_ops/               Renderizar los manifiestos
│   ├── secrets_ops/                Leer secretos de HashiCorp Vault sin imprimirlos
│   ├── lock_ops/                   Un solo despliegue por aplicación a la vez
│   ├── preflight/                  Espacio libre en disco antes de empezar
│   ├── postflight/ y flow_ops/     Verificación de salud opcional por URL
│   └── deploy_record/              Registro del despliegue (fact local y log)
├── examples/
│   ├── empaquetar.sh               Arma el tar.gz reproducible y calcula su SHA-256
│   ├── ejemplo-1-despliegue-completo/   ConfigMap + Deployment + Service + Route
│   └── ejemplo-2-solo-configmap/        Solo ConfigMap con reinicio posterior
├── execution-environment/          Definición del EE (ansible-builder v3) y sus dependencias
├── aap/                            Objetos de AAP como código (YAML revisable)
└── explicacion.html                Explicación didáctica con diagramas ampliables
```

## El playbook mínimo

```yaml
---
- name: Desplegar manifiestos Kubernetes
  hosts: "{{ target }}"
  roles:
    - strategy_deploy_k8s
```

No declara `vars:` ni `vars_files:`. Todo llega por precedencia de variables de Ansible. `target` es el nombre de un host del inventario y viaja en el JSON del lanzamiento.

## Cómo llegan los valores

Las extra_vars tienen la máxima precedencia en Ansible. De menor a mayor:

1. Valores propios del rol.
2. `group_vars/<grupo>.yml`.
3. `host_vars/<host>.yml`.
4. extra_vars del Job Template.
5. extra_vars del lanzamiento por API: ganan siempre.

Reglas para que funcione:

- Cada clave del JSON se llama exactamente igual que la variable que quiere sobrescribir: mayúsculas, minúsculas y guiones bajos importan.
- El archivo de variables debe cargarse solo: `group_vars/<grupo>.yml` o `host_vars/<host>.yml` junto al inventario. Un `vars.yml` suelto no se aplica.
- `target` viaja en el JSON, porque el playbook lo usa en `hosts:`.
- Las credenciales no van en variables de ejecución. El rol rechaza cualquier variable visible con valor cuyo nombre contenga `password`, `passwd`, `token`, `secret`, `api_key`, `client_key` o `kubeconfig` (salvo las propias de `secrets_ops`). Los secretos se leen de HashiCorp Vault mediante `secrets_ops`.

### Entradas del JSON del lanzamiento

| Variable | Obligatoria | Descripción |
|---|---|---|
| `target` | Sí | Host del inventario que representa el clúster y namespace de destino. |
| `app_name` | Sí | Nombre de la aplicación (minúsculas y guiones). |
| `namespace` | Sí | Namespace por omisión para los manifiestos que no declaran uno. |
| `artifact_url` | Sí | URL http o https del `tar.gz` con los manifiestos. |
| `artifact_sha256` | Sí | SHA-256 del paquete; la descarga falla si no coincide. |
| `k8s_manifest_kinds` | Sí | Lista de tipos que el paquete debe traer (ver la siguiente sección). |
| `k8s_restart_after_config` | No | `true` reinicia las cargas tras un cambio de solo configuración. Por omisión no reinicia. |
| `strategy_deploy_k8s_restart_targets` | No | Cargas externas al paquete que también se reinician (lista de `kind`, `name` y `namespace`). |

El resto de variables (`strategy_deploy_k8s_cluster`, `strategy_deploy_k8s_api_url`, `strategy_deploy_k8s_flavor`, directorios, secretos y tiempos) viven en `group_vars` y `host_vars`; cualquiera se puede sobrescribir desde el JSON con su nombre exacto. La lista completa, con tipo y descripción, está en `roles/strategy_deploy_k8s/meta/argument_specs.yml`.

## k8s_manifest_kinds

Es una declaración de lo que el paquete debe contener. No filtra objetos.

| Caso | Resultado |
|---|---|
| Un tipo declarado no está en el paquete | El job falla antes de tocar el clúster. |
| Un tipo declarado está fuera del catálogo (`Secret`, `ConfigMap`, `Service`, `Deployment`, `StatefulSet`, `HorizontalPodAutoscaler`, `Route`) | El job falla antes de tocar el clúster. |
| El paquete trae un tipo del catálogo que no se declaró | Aviso en el log y se aplica igual. |
| La lista falta o está vacía | El job falla. |

Los tipos se aplican por namespace en este orden: configuración (`Secret`, `ConfigMap`), `Service`, cargas (`Deployment`, `StatefulSet`), `HorizontalPodAutoscaler` y `Route`.

## Qué hace el rol, en orden

1. Valida las entradas y rechaza credenciales en variables.
2. Mide el espacio libre, lee los secretos de Vault, toma el lock de la aplicación y abre el registro.
3. Descarga el paquete, verifica el SHA-256 y lo extrae.
4. Clasifica los manifiestos y valida `k8s_manifest_kinds`.
5. Conecta al clúster y comprueba permisos en todos los namespaces del paquete.
6. Renderiza, guarda el estado anterior y aplica cada objeto en el orden indicado.
7. Si hubo un cambio de solo configuración y `k8s_restart_after_config` es `true`, reinicia las cargas.
8. Espera cada rollout y, si se configuró, consulta una URL de salud.
9. Si algo falla: revierte en orden inverso lo aplicado (reaplica el estado previo y elimina lo nuevo).
10. Siempre: borra los temporales, cierra el registro con el resultado (`ok`, `fallido`, `rollback` o `rollback_fallido`) y suelta el lock.

## Los dos ejemplos

Cada carpeta de `examples/` trae el paquete de manifiestos (`paquete/`), las extra_vars (`extra_vars.json`) y el lanzamiento por API (`lanzar.sh`).

- [`ejemplo-1-despliegue-completo`](examples/ejemplo-1-despliegue-completo): Deployment con sondas, recursos, variables de entorno desde un ConfigMap y desde una referencia a un Secret, y volumen desde un ConfigMap; más Service, Route y ConfigMap. `k8s_manifest_kinds: ["ConfigMap","Deployment","Service","Route"]`.
- [`ejemplo-2-solo-configmap`](examples/ejemplo-2-solo-configmap): solo ConfigMap, con `k8s_restart_after_config: true` y la carga a reiniciar indicada en `strategy_deploy_k8s_restart_targets`.

Lanzamiento (el mismo en ambos ejemplos):

```bash
export AAP_URL=https://aap.example.com
export AAP_TOKEN=...            # token de AAP; no se guarda en ningún archivo
export JOB_TEMPLATE_ID=42       # id del Job Template deploy-k8s-dev
./examples/ejemplo-1-despliegue-completo/lanzar.sh
```

El script hace `POST /api/v2/job_templates/<id>/launch/` con `{"extra_vars": <extra_vars.json>}`. En AAP 2.5 o posterior, que atiende por el gateway, defina `AAP_API_PREFIX=/api/controller/v2`. El Job Template debe tener activado "Preguntar al ejecutar" en variables; si no, AAP ignora las extra_vars del lanzamiento.

El paquete se arma con `examples/empaquetar.sh <carpeta> <salida.tar.gz>`, que genera un tar reproducible e imprime su SHA-256 (el que va en `artifact_sha256`). En el flujo real lo hace la herramienta de release y publica el paquete en el repositorio de artefactos.

## Lado AAP

- `execution-environment/execution-environment.yml` (ansible-builder v3), `requirements.yml` (colecciones `kubernetes.core` y `community.okd`), `requirements.txt` (librerías Python) y `bindep.txt` (`tar` y `gzip`). El EE no necesita el binario `oc`.
- `aap/` define como código el EE, el proyecto desde Git, el inventario (leído desde el proyecto), el tipo de credencial para el token de Vault, las credenciales como placeholders y el Job Template. Usan los nombres de variables de la colección `infra.aap_configuration` (`controller_projects`, `controller_templates`, etc.); aplícalos con su rol `dispatch` o tradúcelos a la herramienta de configuración como código que uses.

## Roles incluidos

Solo los que `strategy_deploy_k8s` usa, verificados leyendo las tareas y los `meta/main.yml` (todos con `dependencies: []`). Cada rol se copia completo, sin cambios. Algunos roles traen tareas para Windows o para otras operaciones que esta estrategia no invoca; no se ejecutan porque el destino es la API del clúster desde un nodo Linux, y por eso no se incluyen los roles `win_*` ni `shell_ops`.

| Rol | Operaciones que usa la estrategia |
|---|---|
| `k8s_ops` | `classify`, `connect`, `check_access`, `info`, `apply`, `rollout_restart`, `rollout_status` |
| `file_ops` | `mkdir`, `download`, `delete`, `find`, `copy`, `lineinfile` |
| `archive_ops` | `extract` |
| `template_ops` | `render` |
| `secrets_ops` | `read` (adaptador `openbao`, compatible con HashiCorp Vault KV v2) |
| `lock_ops` | `acquire`, `release` |
| `preflight` | `disk` |
| `postflight` y `flow_ops` | `health` y `http_health` (solo si se define `strategy_deploy_k8s_health_url`) |
| `deploy_record` | `start`, `finish` |

## Validación

```bash
ansible-playbook --syntax-check deploy_k8s.yml -e target=ocp-dev-demo
ansible-lint
```

Ambos pasan (ansible-lint en perfil production). Además se ejecutó el playbook mínimo de punta a punta contra un clúster simulado con los dos ejemplos: el ejemplo 1 aplica los cuatro objetos en el orden configuración, servicio, carga y ruta, y espera el rollout; el ejemplo 2 aplica el ConfigMap, reinicia la carga indicada y espera el rollout; un tipo declarado que no está en el paquete falla antes de tocar el clúster.
