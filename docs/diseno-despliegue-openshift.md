# Diseño del flujo de despliegue en OpenShift con Ansible

Documento de diseño genérico. Ámbito: despliegue de aplicaciones en OpenShift (o Kubernetes) con Ansible Automation Platform (AAP) y los roles atómicos del Ansible Automation Toolkit. Los ejemplos son ficticios. Los secretos no van en este documento, en la plantilla de inventario ni en el inventario generado: solo nombres de credenciales.

Cadena de punta a punta (de izquierda a derecha): prerrequisitos (ServiceAccount, gestor de secretos, execution environment) → inventario (Excel) → roles atómicos → rol de estrategia → playbook → execution environment → job template en AAP → la herramienta de CI/CD o el orquestador de releases lanza el job por la API de AAP.

```mermaid
flowchart LR
  subgraph prerreq [Prerrequisitos]
    ADM[Admin OpenShift: ServiceAccount y rol edit por namespace]
    SEC[Token inicial en el gestor de secretos y rotación]
    EE[EE de AAP: oc y kubernetes.core]
  end
  subgraph build [Build, fuera de Ansible]
    CI[Herramienta de CI/CD: artefacto e imagen]
    REG[Registro de imágenes con tag de versión]
  end
  subgraph inventario [Inventario]
    XLS[Excel de inventario]
    INV[hosts.yml, host_vars y group_vars]
  end
  subgraph aap [AAP]
    JT[Job template: extra_vars con artifact_url]
    PB[Playbook]
    ST[Estrategia block / rescue / always]
  end
  ADM --> SEC
  SEC --> JT
  EE --> JT
  CI --> REG
  REG --> JT
  XLS --> INV
  INV --> JT
  CI -.->|API launch + extra_vars| JT
  JT --> PB --> ST
  ST --> API[API de OpenShift: ConfigMap y Deployment]
```

## Patrón típico con oc manual

Un patrón frecuente junta el build y el despliegue en el mismo recorrido, con usuario y contraseña personales de OpenShift pasados por parámetros:

1. Se genera el código y se hace el build (por ejemplo, el artefacto de la aplicación).
2. Se arma un paquete que incluye el Dockerfile y ese artefacto.
3. Se construye la imagen de contenedor en la máquina donde corre la herramienta de CI/CD o el orquestador de releases.
4. Se hace `oc login` al clúster con usuario y contraseña recibidos como parámetros.
5. Se publica el ConfigMap y el Deployment con `oc`, sobre manifiestos YAML.

El comando típico encadena dos ejecuciones con `&&` sobre el mismo namespace. Los manifiestos suelen vivir en una carpeta por ambiente o por aplicación:

```bash
oc --loglevel=4 -n mi-namespace apply -f manifiestos/configmap-aplicacion.yml && \
oc --loglevel=4 -n mi-namespace replace -f manifiestos/configmap-recursos.yml
```

El primer archivo es el ConfigMap de la aplicación y el segundo el de recursos. Un paso equivalente aplica el Deployment.

Ese modelo funciona, pero no es el adecuado para una automatización auditable: mezcla construir la imagen con publicarla; usa credenciales personales en lugar de un ServiceAccount; y el login y el apply quedan atados a un operador o a un host concreto, sin preflight ni rollback controlado.

## Patrón recomendado con Ansible

La estrategia `strategy_deploy_k8s` aplica los manifiestos YAML recibidos de forma idempotente y cubre los tres escenarios: solo ConfigMap, solo Deployment, y ConfigMap más Deployment. El enfoque anterior tenía dos estrategias (`strategy_deploy_k8s_deployment` y `strategy_deploy_k8s_configmap`); se conservan documentadas más abajo. Consulta la [página interactiva](estrategia-deploy-k8s.html) y los archivos de la [carpeta de diagramas](diagramas/).

La construcción de la imagen queda fuera de Ansible. La herramienta de CI/CD construye la imagen, la publica en el registro de contenedores con un tag de versión y, por separado, publica el `tar.gz` de manifiestos en un repositorio generic de Artifactory. La referencia de la imagen vive en el `deployment.yml`, con el tag que fijó el CI. Ansible no construye imágenes, no las descarga y no hace `oc login` con usuario y contraseña: OpenShift baja la imagen del registro al aplicar el Deployment.

El job template de AAP recibe el JSON de `extra_vars` (`target`, `app_name`, `namespace`, `artifact_url`, `artifact_sha256`, `k8s_manifest_kinds` y, si aplica, `k8s_restart_after_config`). El playbook mínimo `deploy_k8s.yml` solo declara `name`, `hosts: "{{ target }}"` y `roles: [strategy_deploy_k8s]`, sin `vars:` ni `vars_files:`: todo llega por la precedencia de variables, y las extra_vars del Job Template son las de mayor precedencia. Un ejemplo ejecutable de punta a punta está en la carpeta [ansible-platform](../ansible-platform/explicacion.html).

La herramienta de CI/CD o el orquestador de releases se queda en: compilar, construir la imagen, publicarla en el registro, publicar el `tar.gz` de manifiestos y lanzar el job de AAP. El despliegue lo ejecuta AAP.

## Prerrequisitos

Antes de correr el primer job:

1. El administrador de OpenShift crea, en cada namespace a desplegar, un ServiceAccount con el rol `edit` (no se usa un usuario personal). Emite el token inicial (`oc create token --duration`) y lo entrega al equipo de automatización por un canal seguro.
2. Esa credencial inicial se carga en el gestor de secretos de la organización y se programa su rotación. AAP la consume por su nombre (credencial del job template o lookup del gestor). La conexión verifica el token vigente; no lo inventa en el momento del despliegue. `secrets_ops` resuelve secretos por nombre con una cadena de adaptadores: OpenBao (también válido para HashiCorp Vault), Ansible Vault e Infisical. El adaptador del gestor de secretos (p. ej. CyberArk) es nuevo y se incorpora con el mismo patrón, sin cambiar el playbook.
3. Del lado de Ansible, en el execution environment de AAP, van el cliente `oc`, la colección `kubernetes.core` (y, si aplica, `community.okd` o `redhat.openshift`) y la librería Python `kubernetes`. No se instala nada en el clúster de OpenShift ni en sus nodos. Todo el job corre en el EE y le habla a la API por HTTPS, puerto 6443, validando el certificado.

## Inventario

El inventario se genera desde la plantilla Excel `inventario-plantilla.xlsx`. No se edita el YAML a mano. Solo se exportan las filas con `estado = activo`. En AAP se carga como objeto Inventory.

Hay dos tipos de destino, en hojas distintas, porque no se conectan igual:

- **servidores**: Linux (y más adelante Windows) por SSH, para desplegar o para gestionar el sistema operativo. Los grupos permiten apuntar un playbook solo a `apps`, `database`, una `aplicacion` o un `sitio`.
- **k8s_destinos**: una fila por clúster + namespace + entorno. No van el master ni los workers. Ansible usa `ansible_connection: local` en el EE y habla con `k8s_api_url`.

En un predio con 15 servidores Linux de producción (10 de aplicación, datos, balanceador o proxy, y 5 nodos del clúster), el inventario de despliegue lleva los 10 servidores más una fila de API por cada namespace a publicar. Los 5 nodos de OpenShift 4 no se agregan para desplegar: el clúster maneja su propio sistema operativo (RHCOS). Si más adelante hubiera que auditar esos nodos, sería otro alcance y se coordinaría con los administradores de OpenShift.

Los grupos no se escriben a mano. Se derivan de campos estructurados: `linux` o `windows` según `so`; `dev`, `cert` y `prod` según `entorno`; `apps`, `database`, `loadbalancers`, `proxies` y `saltos` según `funcion`; `app_mi-app` según `aplicacion`; `sitio_dc_principal` según `sitio`; y, en destinos de API, `k8s_api` y `cluster_<cluster>`.

### Hoja servidores

Obligatorios: `hostname`, `ip_gestion` (pasa a `ansible_host`), `entorno` (dev, cert, prod), `estado` (en_alta, activo, baja), `so`, `funcion` (app, db, lb, proxy, salto), `aplicacion`, `sitio`, `cmdb_ci`, `owner`, `criticidad`, `ansible_user`, `puerto_ssh`, `credencial_ssh` (nombre de la credencial en AAP o en el gestor de secretos), `ventana_cambio`, `despliegue_habilitado`.

Opcionales: `salto` (bastion; debe existir como fila con `funcion = salto`), `descripcion`.

Ayuda, no se exporta: `chequeo`.

### Hoja k8s_destinos (fila de la API de OpenShift)

Obligatorios: `destino` (nombre en el inventario, por ejemplo `ocp-prod-mi-app`), `entorno`, `estado`, `cluster`, `k8s_api_url` (HTTPS, puerto 6443), `k8s_namespace`, `k8s_credential` (nombre de la credencial Bearer Token en AAP o en el gestor de secretos; nunca el token), `k8s_validate_certs` (en producción, `si`), `aplicacion`, `sitio`, `cmdb_ci`, `owner`, `criticidad`, `ventana_cambio`, `despliegue_habilitado`.

Opcionales: `descripcion`.

Ayuda, no se exporta: `chequeo`.

### Criterio de los campos

El inventario se recorre por aplicación, ambiente, función y sitio. Por eso esos valores van en columnas estructuradas y alimentan los grupos, en lugar de una columna libre de grupos que introduce errores de tipeo.

Campos pensados para la práctica de AAP, CMDB y despliegue en OpenShift:

- `aplicacion`: permite apuntar un playbook al servicio de negocio (grupo `app_mi-app`).
- `ansible_user` y `credencial_ssh`: cuenta de servicio y nombre de la credencial de máquina; sin secretos en el Excel.
- `salto`: bastion, habitual cuando no hay SSH directo a producción.
- `ventana_cambio` y `despliegue_habilitado`: control de CAB y congelamiento, sin borrar el destino.
- `estado` (`en_alta`, `activo`, `baja`): onboarding y retiro ordenado; solo `activo` se exporta.
- En destinos de API: `destino`, `cluster`, `k8s_api_url`, `k8s_namespace`, `k8s_credential`, `k8s_validate_certs`.
- `cmdb_ci` y `owner`: el cambio se asocia al CI y al equipo responsable.
- `descripcion`, opcional.

La hoja `listas` concentra los valores de las listas desplegables (ambientes, funciones, sitios, ventanas, aplicaciones, clústeres). Los valores nuevos se agregan ahí, no a mano en la celda.

### Inventario generado (ejemplo)

`inventories/prod/hosts.yml` (extracto; no se exporta `app-prod-03` porque está `en_alta`):

```yaml
---
all:
  children:
    linux:
      children:
        prod:
          children:
            saltos:
              hosts:
                salto-prod-01:
                  ansible_host: 192.0.2.10
                  ansible_port: 22
                  ansible_user: svc-ansible
            apps:
              hosts:
                app-prod-01:
                  ansible_host: 192.0.2.11
                  ansible_port: 22
                  ansible_user: svc-ansible
                app-prod-02:
                  ansible_host: 192.0.2.12
                  ansible_port: 22
                  ansible_user: svc-ansible
                app-prod-portal-01:
                  ansible_host: 192.0.2.41
                  ansible_port: 22
                  ansible_user: svc-ansible
            database:
              hosts:
                db-prod-01:
                  ansible_host: 192.0.2.21
                  ansible_port: 22
                  ansible_user: svc-ansible
                db-prod-02:
                  ansible_host: 192.0.2.22
                  ansible_port: 22
                  ansible_user: svc-ansible
            loadbalancers:
              hosts:
                lb-prod-01:
                  ansible_host: 192.0.2.31
                  ansible_port: 22
                  ansible_user: svc-ansible
            proxies:
              hosts:
                proxy-prod-01:
                  ansible_host: 192.0.2.32
                  ansible_port: 22
                  ansible_user: svc-ansible
        k8s_api:
          hosts:
            ocp-prod-mi-app:
            ocp-prod-portal:
        app_mi-app:
          hosts:
            app-prod-01:
            app-prod-02:
            db-prod-01:
            db-prod-02:
            lb-prod-01:
            proxy-prod-01:
            ocp-prod-mi-app:
        app_portal:
          hosts:
            app-prod-portal-01:
            ocp-prod-portal:
        cluster_ocp_prod:
          hosts:
            ocp-prod-mi-app:
            ocp-prod-portal:
```

`inventories/prod/host_vars/app-prod-01.yml`:

```yaml
---
ansible_host: 192.0.2.11
ansible_port: 22
ansible_user: svc-ansible
credencial_ssh: aap-ssh-linux-prod
ansible_ssh_common_args: "-o ProxyJump=svc-ansible@salto-prod-01"
cmdb_ci: CI-APP-P01
aplicacion: mi-app
criticidad: alta
ventana_cambio: sab_22-06
despliegue_habilitado: true
```

`inventories/prod/host_vars/ocp-prod-mi-app.yml`:

```yaml
---
ansible_connection: local
cluster: ocp-prod
k8s_api_url: https://api.ocp-prod.example.com:6443
k8s_namespace: mi-namespace
k8s_credential: aap-ocp-prod-mi-app-sa
k8s_validate_certs: true
aplicacion: mi-app
cmdb_ci: CI-OCP-MIAPP-P
criticidad: alta
ventana_cambio: sab_22-06
despliegue_habilitado: true
```

`inventories/prod/group_vars/k8s_api.yml` fija `ansible_connection: local`. El token lo inyecta AAP en el EE (`K8S_AUTH_HOST`, `K8S_AUTH_API_KEY`) desde la credencial `k8s_credential`, o lo resuelve `secrets_ops` al inicio del job. La contraseña o clave SSH, igual, desde `credencial_ssh`. Nada de eso va en el Excel.

En certificación el patrón es el mismo (`ocp-cert-mi-app`, `aap-ssh-linux-cert`, `salto-cert-01`). En desarrollo no hay bastion y la ventana es `sin_restriccion`.

## Roles atómicos

Nombres genéricos, con adaptadores (regla Lego). Cada uno hace una sola cosa. El rol de copia que ya existe se reutiliza en despliegues Linux por SSH; en OpenShift no hace falta copiar archivos a los nodos: los objetos se aplican por API.

### secrets_ops (adaptador del gestor de secretos) — NUEVO el adaptador

- Propósito: resolver un secreto por su nombre estándar, sin que el playbook sepa el backend.
- Entrada: nombre de la credencial o del secreto, backend del gestor de secretos (p. ej. CyberArk).
- Salida: el valor queda disponible para el runtime (o lo inyecta AAP al arrancar el job). Nunca se registra el secreto en log ni en `deploy_record`.
- En este flujo cubre la credencial de Artifactory y el token del ServiceAccount (si no lo inyecta ya la credencial del job template).

### k8s_ops, operación connect

- Propósito: validar la conexión al clúster y los permisos en todos los namespaces del paquete, antes de aplicar nada. También se comprueba `despliegue_habilitado` y la `ventana_cambio`.
- Entrada: `k8s_api_url`, token (inyectado), `k8s_validate_certs` y los namespaces del paquete.
- Salida: apto o fallo. Un 401 es token inválido; un 403 es token válido sin permiso suficiente. En ambos casos no se despliega.

### file_ops, operación download

- Propósito: bajar el `tar.gz` de manifiestos desde `artifact_url` (repositorio generic de Artifactory), verificar el SHA-256 y descomprimirlo. No se trae código desde Git. No se usa para bajar ni para construir la imagen: la imagen ya está en el registro, referenciada en el Deployment.
- Entrada: `file_ops_url` (viene de `artifact_url`), `file_ops_checksum` (`artifact_sha256`, obligatorio) y, si hace falta, la credencial resuelta con `secrets_ops`.
- Salida: directorio local en el EE con los YAML. Si el checksum no coincide, se aborta.

### k8s_ops, operación classify — NUEVO

- Propósito: listar todos los YAML del paquete (con `file_ops.find`), leer el campo `kind` de cada documento, agruparlos y comprobarlos contra `k8s_manifest_kinds`, que es obligatoria.
- Soporta un YAML con varios documentos separados por `---`, con el filtro `from_yaml_all` de Ansible.
- Valida cada kind contra la lista permitida (Secret, ConfigMap, Service, Deployment, StatefulSet, HorizontalPodAutoscaler, Route). Si aparece otro, o falta `kind`, el job falla aquí, sin tocar el clúster.
- `k8s_manifest_kinds` es una declaración, no un filtro. Si un tipo declarado no está en el paquete, o está fuera del catálogo, el job falla aquí. Si el paquete trae un tipo permitido que no se declaró, se emite un aviso y se aplica igual.
- Salida: `k8s_ops_classified`, manifiestos agrupados por namespace y por kind: `config`, `service`, `workload`, `route`. El `namespace` del JSON es el valor por defecto; si un YAML trae `metadata.namespace`, ese manda.

### template_ops, operación render

- Propósito: reemplazar los placeholders de las plantillas, si los hay (namespace, tag), y dejar los manifiestos listos.
- Entrada: plantillas o YAML del paquete, `namespace` y demás valores de ambiente.
- Salida: manifiestos YAML listos para aplicar. La imagen y el tag del Deployment ya vienen fijados por el CI cuando no hay placeholder.

### k8s_ops, operación info

- Propósito: guardar el estado actual de cada objeto, para poder revertir.
- Entrada: sesión, namespace y recursos a consultar.
- Salida: estado anterior de los recursos.

### k8s_ops, operación apply

- Propósito: aplicar los manifiestos en el orden que armó `classify`, dentro de cada namespace: Secret y ConfigMap, luego Service, después Deployment o StatefulSet, y al final Route.
- Entrada: sesión, namespace y manifiestos.
- Salida: resultado de la API (creado o actualizado). No espera el rollout; eso es `rollout_status`.
- Implementación: `kubernetes.core.k8s` con server-side apply (`state: present`), que crea el objeto si no existe y lo actualiza si existe. Cubre en una sola operación el `apply` y el `replace` de hoy.

### k8s_ops, operación rollout_restart — NUEVO

- Propósito: reiniciar el Deployment para que los pods tomen un ConfigMap nuevo.
- Solo corre si vino ConfigMap, no vino Deployment y `k8s_restart_after_config` es `true`. Si el flag no se envía, vale `false`: la config queda aplicada y los pods la toman cuando se reinicien.
- Cuando viene un Deployment, este paso no corre: el rollout se dispara solo.

### k8s_ops, operación rollout_status

- Propósito: esperar a que cada Deployment o StatefulSet quede listo (réplicas disponibles).
- Solo corre si hubo Deployment o restart.
- Si falla, la estrategia entra al rescue.

### k8s_ops, operación rollback

- Propósito: volver el Deployment a la imagen anterior (por digest) o a una revisión indicada.
- El resto de objetos se restaura reaplicando el estado que guardó `info`.

### deploy_record, operaciones start y finish

- Propósito: dejar trazabilidad de quién desplegó, qué aplicación, en qué destino y con qué resultado.
- Entrada: aplicación, entorno, destino, versión, resultado, tiempos.
- Salida: `start` abre el registro al inicio; `finish` lo cierra en el `always`, haya ido bien o mal. No incluye secretos.
- Falta: campo `change_id` en `deploy_record`.

El rol escribe **dos archivos**. Solo `finish` (paso 12) escribe, y solo si cambió la versión, el resultado no fue `ok` o no había registro anterior: una segunda corrida idéntica no genera cambios. `start` (paso 3) no escribe: lee el fact local para saber la versión anterior.

**Fact local** (estándar de Ansible): `/etc/ansible/facts.d/deploy_<app>.fact` (ejemplo: `deploy_ms-pagos.fact`).

- La carpeta `/etc/ansible/facts.d` es el directorio estándar de custom facts locales de Ansible. El formato JSON es el que Ansible acepta para esos archivos `.fact`.
- Ansible lo lee solo durante `gather_facts` y lo expone como `ansible_local.deploy_<app>`. `start` también lo lee de forma directa, así funciona aunque el playbook tenga `gather_facts: false`.
- El contenido lo definimos nosotros: `version` (la versión activa), `estado_nodo` y `artifact_checksum`.
- `finish` lo escribe; `start` lo lee en el siguiente despliegue.
- La ruta se configura con `deploy_record_facts_dir`.

**Log de despliegues** (nuestro, no es de Ansible): `<deploy_record_log_dir>/<app>.log` (ejemplo: `/var/log/despliegues/ms-pagos.log`).

- El nombre y la ruta los definimos nosotros y se pueden cambiar.
- Cada despliegue agrega una línea JSON con la versión intentada, el resultado (`ok`, `fallido` o `rollback`), la fecha y los orígenes de los secretos (nunca los valores).
- De forma opcional envía esa misma línea a un colector (`deploy_record_ship_url`).
- Rota por tamaño: `deploy_record_log_max_bytes` y `deploy_record_log_keep`.

## Enfoque anterior: dos estrategias

Antes se plantearon dos roles de estrategia, uno por tipo de cambio:

- `strategy_deploy_k8s_deployment`: solo el Deployment. Aplica el manifiesto de carga de trabajo y espera el rollout.
- `strategy_deploy_k8s_configmap`: solo el ConfigMap. Aplica la configuración y, si se pide, reinicia el Deployment ya existente.

Ese enfoque no cubría, en un solo rol, el caso de ConfigMap más Deployment ni un paquete con varios kinds. Se conservan documentadas. La estrategia que se implementa es la única que sigue: `strategy_deploy_k8s`.

## Rol de estrategia: strategy_deploy_k8s (NUEVO)

Un solo rol cubre los tres escenarios. Corre contra un destino del grupo `k8s_api` (conexión local), elegido con `hosts: "{{ target }}"`. No hay una variable que declare el tipo: `k8s_ops.classify` lee el kind y decide.

**Preparación** (antes del `block`)

1. `secrets_ops.read` (adaptador del gestor de secretos (p. ej. CyberArk), **NUEVO**): trae la credencial de Artifactory y el token del clúster.
2. `k8s_ops.connect`: valida la conexión al clúster y los permisos en todos los namespaces del paquete.
3. `deploy_record.start`: abre el registro del despliegue y lee el fact local de la versión anterior.

**block**

4. `file_ops.download`: baja el `tar.gz`, verifica el SHA-256 y lo descomprime.
5. `k8s_ops.classify` **NUEVO**: lista, lee el kind, valida y agrupa por namespace y por kind. Si aparece un kind no permitido, falla aquí, sin tocar el clúster.
6. `template_ops.render`: reemplaza placeholders, si los hay.
7. `k8s_ops.info`: guarda el estado actual de cada objeto.
8. `k8s_ops.apply`: aplica en orden config, service, workload y route, por namespace.
9. `k8s_ops.rollout_restart` **NUEVO**: solo si vino ConfigMap sin Deployment y `k8s_restart_after_config` es `true`.
10. `k8s_ops.rollout_status`: espera cada Deployment, si hubo Deployment o restart.

**rescue**

11. Revierte en orden inverso: `k8s_ops.rollback` del Deployment y `k8s_ops.apply` del estado guardado en el paso 7 para el resto.

**always**

12. `deploy_record.finish`: cierra el registro con OK o FALLÓ. Escribe el fact local y una línea en el log, si corresponde.

**Los tres escenarios** (lo que cambia es el contenido del paquete, que lo arma el CI; en el JSON cambian los tipos declarados y, en solo ConfigMap, el flag de reinicio):

| Escenario | Paquete | JSON | Pasos del block |
|---|---|---|---|
| Solo Deployment | `deployment.yml` | `k8s_manifest_kinds: ["Deployment"]` | 8 y 10 |
| Solo ConfigMap | `configmap.yml` | `k8s_manifest_kinds: ["ConfigMap"]` y `k8s_restart_after_config: true` | 8, 9 si el flag está en `true`, 10 |
| ConfigMap y Deployment | Los dos | `k8s_manifest_kinds: ["ConfigMap", "Deployment"]` | 8 (config primero) y 10, sin restart |

## JSON del Job Template

Obligatorios: `target` (alias del inventario; elige el clúster), `app_name`, `namespace`, `artifact_url` (`tar.gz` de manifiestos en un repositorio generic de Artifactory) y `artifact_sha256`. También es obligatoria `k8s_manifest_kinds` (lista de tipos que el paquete debe traer; ver `classify`). Opcionales: `k8s_restart_after_config` (por defecto `false`; solo importa en solo ConfigMap) y `strategy_deploy_k8s_restart_targets` (cargas externas al paquete que se reinician tras el cambio de configuración). Las claves del JSON se llaman exactamente igual que las variables; las extra_vars ganan sobre `group_vars`, `host_vars` y los valores del rol.

Las credenciales nunca van en el JSON: salen de las Credentials de AAP o del gestor de secretos, vía `secrets_ops.read`, e inyectadas como variables de entorno o archivos.

**Solo ConfigMap**

```json
{
  "target": "ocp-dev-pagos",
  "app_name": "ms-pagos",
  "namespace": "pagos-dev",
  "artifact_url": "https://artifactory.example.com/generic/ms-pagos/1.4.3/manifests.tar.gz",
  "artifact_sha256": "c3d4e5f67890abcdef1234567890abcdef1234567890abcdef1234567890ab12",
  "k8s_manifest_kinds": ["ConfigMap"],
  "k8s_restart_after_config": true,
  "strategy_deploy_k8s_restart_targets": [
    {"kind": "Deployment", "name": "ms-pagos", "namespace": "pagos-dev"}
  ]
}
```

**Solo Deployment**

```json
{
  "target": "ocp-dev-pagos",
  "app_name": "ms-pagos",
  "namespace": "pagos-dev",
  "artifact_url": "https://artifactory.example.com/generic/ms-pagos/1.4.2/manifests.tar.gz",
  "artifact_sha256": "ab12cdef34567890abcdef1234567890abcdef1234567890abcdef1234567890",
  "k8s_manifest_kinds": ["Deployment"]
}
```

**ConfigMap y Deployment**

```json
{
  "target": "ocp-dev-pagos",
  "app_name": "ms-pagos",
  "namespace": "pagos-dev",
  "artifact_url": "https://artifactory.example.com/generic/ms-pagos/1.5.0/manifests.tar.gz",
  "artifact_sha256": "e5f67890abcdef1234567890abcdef1234567890abcdef1234567890abcdef12",
  "k8s_manifest_kinds": ["ConfigMap", "Deployment"]
}
```

## De capa en capa: cómo viajan las variables

El ejemplo concreto es el escenario de **solo Deployment** de `ms-pagos` `1.4.2`, con `namespace: pagos-dev` y `target: ocp-dev-pagos`. En cada capa se muestra la **clave y el valor**. La variable solo cambia de nombre al llegar al rol atómico.

En **solo ConfigMap** el JSON declara `k8s_manifest_kinds: ["ConfigMap"]`, añade `k8s_restart_after_config: true` y la carga a reiniciar en `strategy_deploy_k8s_restart_targets`, y cambian `artifact_url` (`https://artifactory.example.com/generic/ms-pagos/1.4.3/manifests.tar.gz`) y `artifact_sha256`. En **ConfigMap + Deployment** cambian la URL (`https://artifactory.example.com/generic/ms-pagos/1.5.0/manifests.tar.gz`), el hash y los tipos declarados (`["ConfigMap", "Deployment"]`). El flag no va.

Los nombres de las variables atómicas salen de `argument_specs.yml` del laboratorio v2.13.0. Los marcados como **NUEVO** son propuestos (`k8s_ops.classify`, `k8s_ops.rollout_restart`, el adaptador de gestor de secretos (p. ej. CyberArk) en `secrets_ops.read`, y el propio `strategy_deploy_k8s`).

### Variables del JSON del Job Template

| Variable | Origen | 1. JSON del Job Template | 2. AAP extra_vars | 3. Execution Environment | 4. Playbook deploy_k8s.yml | 5. strategy_deploy_k8s | 6. Rol atómico · paso |
|---|---|---|---|---|---|---|---|
| `target` | JSON (obligatorio) | `target: ocp-dev-pagos` | `target: ocp-dev-pagos` | `extra_vars.json<br>target: ocp-dev-pagos` | `hosts: "{{ target }}"<br>→ host del inventario<br>ocp-dev-pagos` | `No entra a la estrategia.<br>Solo elige el clúster.` | `No aplica a un atómico.<br>Resuelve el inventario.` |
| `app_name` | JSON (obligatorio) | `app_name: ms-pagos` | `app_name: ms-pagos` | `extra_vars.json<br>app_name: ms-pagos` | `Sin vars: en el playbook.<br>El rol lee app_name<br>por su nombre, como llega.` | `app_name: ms-pagos` | `deploy_record.start / .finish<br>deploy_record_app: ms-pagos<br>pasos 3 y 12` |
| `namespace` | JSON (obligatorio) | `namespace: pagos-dev` | `namespace: pagos-dev` | `extra_vars.json<br>namespace: pagos-dev` | `Sin vars: en el playbook.<br>El rol lee namespace<br>por su nombre, como llega.` | `namespace: pagos-dev<br>Default; gana metadata.namespace<br>del YAML, si viene.` | `k8s_ops.classify / info / apply /<br>rollout_* / rollback<br>k8s_ops_namespace: pagos-dev<br>pasos 5, 7, 8, 9, 10 y 11` |
| `artifact_url` | JSON (obligatorio) | `artifact_url: https://artifactory.example.com/generic/ms-pagos/1.4.2/manifests.tar.gz` | `artifact_url: https://artifactory.example.com/generic/ms-pagos/1.4.2/manifests.tar.gz` | `extra_vars.json<br>artifact_url: https://artifactory.example.com/generic/ms-pagos/1.4.2/manifests.tar.gz` | `Sin vars: en el playbook.<br>El rol lee artifact_url<br>por su nombre, como llega.` | `artifact_url: https://artifactory.example.com/generic/ms-pagos/1.4.2/manifests.tar.gz` | `file_ops.download<br>file_ops_url: https://artifactory.example.com/generic/ms-pagos/1.4.2/manifests.tar.gz<br>paso 4` |
| `artifact_sha256` | JSON (obligatorio) | `artifact_sha256: ab12cdef34567890abcdef1234567890abcdef1234567890abcdef1234567890` | `artifact_sha256: ab12cdef34567890abcdef1234567890abcdef1234567890abcdef1234567890` | `extra_vars.json<br>artifact_sha256: ab12cdef34567890abcdef1234567890abcdef1234567890abcdef1234567890` | `Sin vars: en el playbook.<br>El rol lee artifact_sha256<br>por su nombre, como llega.` | `artifact_sha256: ab12cdef34567890abcdef1234567890abcdef1234567890abcdef1234567890` | `file_ops.download<br>file_ops_checksum: ab12cdef34567890abcdef1234567890abcdef1234567890abcdef1234567890<br>paso 4<br>También: deploy_record_artifact_checksum<br>pasos 3 y 12` |
| `k8s_manifest_kinds` | JSON (obligatorio) | `k8s_manifest_kinds: ["Deployment"]` | `k8s_manifest_kinds: ["Deployment"]` | `extra_vars.json<br>k8s_manifest_kinds: ["Deployment"]` | `Sin vars: en el playbook.<br>El rol lee k8s_manifest_kinds<br>por su nombre, como llega.` | `k8s_manifest_kinds: ["Deployment"]` | `k8s_ops.classify<br>k8s_ops_kinds: ["Deployment"]<br>Declaración: el paquete debe traer<br>esos tipos; si falta uno o está fuera<br>del catálogo, falla.<br>paso 5` |
| `k8s_restart_after_config` | JSON (opcional) | `No viene en este ejemplo<br>(solo Deployment).<br>Default del rol: false<br>En solo ConfigMap: true` | `No es extra_vars en este job.<br>Vale el default: false` | `No está en extra_vars.json.<br>El rol aplica false.` | `Sin vars: en el playbook.<br>El rol lee k8s_restart_after_config<br>por su nombre, como llega.` | `k8s_restart_after_config: false<br>Con Deployment se ignora.<br>Solo manda en solo ConfigMap.` | `La estrategia lo evalúa en el paso 9.<br>Si fuera true y solo ConfigMap:<br>k8s_ops.rollout_restart  NUEVO` |

### Variables del inventario (no van en el JSON)

| Variable | Origen | 1. JSON del Job Template | 2. AAP extra_vars | 3. Execution Environment | 4. Playbook deploy_k8s.yml | 5. strategy_deploy_k8s | 6. Rol atómico · paso |
|---|---|---|---|---|---|---|---|
| `ansible_connection` | Inventario | `—` | `—` | `host_vars/ocp-dev-pagos.yml<br>ansible_connection: local` | `El playbook corre en ocp-dev-pagos<br>con conexión local<br>(API del clúster, no SSH).` | `La estrategia no la pisa.` | `No es variable de un atómico.<br>AAP/Ansible la usa al conectar.` |
| `cluster` | Inventario | `—` | `—` | `host_vars/ocp-dev-pagos.yml<br>cluster: ocp-dev` | `Disponible como host_vars<br>del host ocp-dev-pagos.` | `cluster: ocp-dev` | `k8s_ops.connect<br>k8s_ops_cluster: ocp-dev<br>paso 2` |
| `k8s_api_url` | Inventario | `—` | `—` | `host_vars/ocp-dev-pagos.yml<br>k8s_api_url: https://api.ocp-dev.example.com:6443` | `Disponible como host_vars<br>del host ocp-dev-pagos.` | `k8s_api_url: https://api.ocp-dev.example.com:6443` | `k8s_ops.connect<br>k8s_ops_api_url: https://api.ocp-dev.example.com:6443<br>paso 2` |
| `k8s_credential` | Inventario | `—` | `—` | `host_vars/ocp-dev-pagos.yml<br>k8s_credential: aap-ocp-dev-pagos-sa<br>(solo el NOMBRE)` | `El playbook no recibe el token.<br>Solo el nombre de la credencial.` | `k8s_credential: aap-ocp-dev-pagos-sa` | `AAP o gestor de secretos (p. ej. CyberArk) resuelven el token.<br>secrets_ops.read lo deja en el fact.<br>Nunca viaja en el JSON.` |
| `k8s_validate_certs` | Inventario | `—` | `—` | `group_vars/k8s_api.yml<br>k8s_validate_certs: true` | `Disponible como group_vars<br>del grupo k8s_api.` | `k8s_validate_certs: true` | `k8s_ops.connect (y el resto de<br>operaciones) usan validate_certs: true<br>en el lab v2.12.0.<br>No hay variable k8s_ops_* equivalente.` |

### Credenciales (nunca van en el JSON ni en el repositorio)

| Variable | Origen | 1. JSON del Job Template | 2. AAP extra_vars | 3. Execution Environment | 4. Playbook deploy_k8s.yml | 5. strategy_deploy_k8s | 6. Rol atómico · paso |
|---|---|---|---|---|---|---|---|
| `secrets_ops_backend` **NUEVO** | Estrategia / gestor de secretos (p. ej. CyberArk) | `—` | `—` | `AAP monta la credencial en el EE<br>(archivo o variable de entorno).<br>No va en extra_vars.json.` | `El playbook no declara el secreto.<br>La estrategia llama a secrets_ops.read.` | `secrets_ops_backend: secrets_manager<br>(adaptador NUEVO; en v2.12.0<br>existen ansible_vault, infisical, openbao)` | `secrets_ops.read  NUEVO (adaptador)<br>secrets_ops_backend: secrets_manager<br>paso 1` |
| `secrets_ops_fallback` **NUEVO** | Estrategia | `—` | `—` | `—` | `—` | `secrets_ops_fallback: []` | `secrets_ops.read<br>secrets_ops_fallback: []<br>paso 1` |
| `secrets_ops_names` **NUEVO** | Estrategia | `—` | `—` | `—` | `—` | `secrets_ops_names:<br>  [artifactory_user, artifactory_pass, ocp_token]` | `secrets_ops.read<br>secrets_ops_names:<br>  [artifactory_user, artifactory_pass, ocp_token]<br>paso 1` |
| `secrets_ops_map` **NUEVO** | Estrategia | `—` | `—` | `—` | `—` | `secrets_ops_map:<br>  artifactory_user: {path: aap/artifactory#username}<br>  artifactory_pass: {path: aap/artifactory#password}<br>  ocp_token: {path: aap/openshift/ocp-dev-pagos#token}` | `secrets_ops.read<br>Mismo mapa, paso 1.<br>Los valores nunca se imprimen.` |
| `secrets_ops_fact` **NUEVO** | Estrategia | `—` | `—` | `—` | `—` | `secrets_ops_fact: deploy_secrets` | `secrets_ops.read<br>secrets_ops_fact: deploy_secrets<br>Salida: deploy_secrets.ocp_token, etc.<br>paso 1` |
| `secrets_ops_backend_options` **NUEVO** | Estrategia | `—` | `—` | `—` | `—` | `secrets_ops_backend_options:<br>  secrets_manager:<br>    url: https://secrets.example.com<br>    validate_certs: true` | `secrets_ops.read<br>Mismas opciones, paso 1.<br>El token del gestor no va aquí.` |
| `ocp_token / k8s_ops_token` | Credencial AAP / gestor de secretos (p. ej. CyberArk) | `—` | `—` | `Llega al EE como archivo o<br>variable de entorno, no en<br>extra_vars.json.` | `El playbook no la declara.` | `k8s_ops_token: {{ deploy_secrets.ocp_token }}<br>(secreto)` | `k8s_ops.connect<br>k8s_ops_auth: token<br>k8s_ops_token: (secreto)<br>paso 2` |

### Variables que arma la estrategia (prefijos atómicos)

| Variable | Origen | 1. JSON del Job Template | 2. AAP extra_vars | 3. Execution Environment | 4. Playbook deploy_k8s.yml | 5. strategy_deploy_k8s | 6. Rol atómico · paso |
|---|---|---|---|---|---|---|---|
| `file_ops_dest` | La elige la estrategia | `—` | `—` | `—` | `—` | `file_ops_dest: /tmp/strategy-deploy-k8s/ms-pagos/manifests.tar.gz` | `file_ops.download<br>file_ops_dest: /tmp/strategy-deploy-k8s/ms-pagos/manifests.tar.gz<br>Descomprime en /tmp/strategy-deploy-k8s/ms-pagos<br>paso 4` |
| `file_ops_paths / file_ops_patterns` | classify usa file_ops.find | `—` | `—` | `—` | `—` | `file_ops_paths: [/tmp/strategy-deploy-k8s/ms-pagos]<br>file_ops_patterns: [*.yml, *.yaml]` | `file_ops.find  (lo llama classify)<br>file_ops_paths: [/tmp/strategy-deploy-k8s/ms-pagos]<br>file_ops_patterns: [*.yml, *.yaml]<br>paso 5` |
| `k8s_ops_src` **NUEVO** | Propuesto (classify) NUEVO | `—` | `—` | `—` | `—` | `k8s_ops_src: /tmp/strategy-deploy-k8s/ms-pagos` | `k8s_ops.classify  NUEVO<br>k8s_ops_src: /tmp/strategy-deploy-k8s/ms-pagos<br>paso 5<br>Después, apply puede usar<br>k8s_ops_src o k8s_ops_definition<br>con cada manifiesto, paso 8.` |
| `k8s_ops_classified` **NUEVO** | Salida de classify NUEVO | `—` | `—` | `—` | `—` | `Lo deja classify; la estrategia<br>lo lee para apply, info y rollout.` | `k8s_ops.classify  NUEVO<br>k8s_ops_classified:<br>  pagos-dev:<br>    config: []<br>    service: []<br>    workload: [deployment.yml]<br>    route: []<br>paso 5 (salida)` |
| `template_ops_src / template_ops_dest` | Si hay placeholders .j2 | `—` | `—` | `—` | `—` | `Si el paquete trae .j2:<br>template_ops_src: /tmp/strategy-deploy-k8s/ms-pagos/deployment.yml.j2<br>template_ops_dest: /tmp/strategy-deploy-k8s/ms-pagos/deployment.yml<br>Si no hay placeholders, se omite el paso 6.` | `template_ops.render<br>template_ops_src / template_ops_dest<br>como arriba, paso 6` |
| `k8s_ops_flavor / k8s_ops_auth` | Default de la estrategia | `—` | `—` | `—` | `—` | `k8s_ops_flavor: openshift<br>k8s_ops_auth: token` | `k8s_ops.connect<br>k8s_ops_flavor: openshift<br>k8s_ops_auth: token<br>paso 2` |
| `k8s_ops_connection` | Salida de k8s_ops.connect | `—` | `—` | `—` | `—` | `Lo deja connect; se reusa en<br>info, apply, rollout y rollback.` | `k8s_ops.connect  (salida)<br>k8s_ops_connection: (dict de sesión)<br>Entrada de info, apply, rollout_restart,<br>rollout_status y rollback<br>pasos 2, 7, 8, 9, 10 y 11` |
| `k8s_ops_kind / k8s_ops_name / k8s_ops_save_as` | Sale de k8s_ops_classified | `—` | `—` | `—` | `—` | `k8s_ops_kind: Deployment<br>k8s_ops_name: ms-pagos<br>k8s_ops_save_as: k8s_app_anterior` | `k8s_ops.info<br>k8s_ops_kind: Deployment<br>k8s_ops_name: ms-pagos<br>k8s_ops_namespace: pagos-dev<br>k8s_ops_save_as: k8s_app_anterior<br>paso 7` |
| `k8s_ops_definition / k8s_ops_state` | Sale de los manifiestos | `—` | `—` | `—` | `—` | `k8s_ops_src o k8s_ops_definition:<br>  /tmp/strategy-deploy-k8s/ms-pagos/deployment.yml<br>k8s_ops_state: present` | `k8s_ops.apply<br>k8s_ops_src: /tmp/strategy-deploy-k8s/ms-pagos/deployment.yml<br>k8s_ops_namespace: pagos-dev<br>k8s_ops_state: present<br>k8s_ops_connection: (sesión)<br>paso 8` |
| `k8s_ops_wait_timeout` | Default de la estrategia | `—` | `—` | `—` | `—` | `k8s_ops_wait_timeout: 600` | `k8s_ops.rollout_status<br>k8s_ops_name: ms-pagos<br>k8s_ops_namespace: pagos-dev<br>k8s_ops_wait_timeout: 600<br>paso 10` |
| `k8s_ops.rollout_restart (vars)` **NUEVO** | Propuesto NUEVO | `—` | `—` | `—` | `—` | `En este ejemplo (solo Deployment)<br>NO se llama. Solo si hay ConfigMap<br>sin Deployment y el flag es true.` | `k8s_ops.rollout_restart  NUEVO<br>k8s_ops_name: ms-pagos<br>k8s_ops_namespace: pagos-dev<br>k8s_ops_connection: (sesión)<br>paso 9 (omitido aquí)` |
| `k8s_ops_container / k8s_ops_previous_image` | Salida de k8s_ops.info | `—` | `—` | `—` | `—` | `Las lee del fact k8s_app_anterior<br>si el job entra en Rescue.` | `k8s_ops.rollback<br>k8s_ops_name: ms-pagos<br>k8s_ops_namespace: pagos-dev<br>k8s_ops_container: ms-pagos<br>k8s_ops_previous_image:<br>  (imagen anterior, la dejó info)<br>paso 11 (solo si falla)` |

### Registro del despliegue (deploy_record)

| Variable | Origen | 1. JSON del Job Template | 2. AAP extra_vars | 3. Execution Environment | 4. Playbook deploy_k8s.yml | 5. strategy_deploy_k8s | 6. Rol atómico · paso |
|---|---|---|---|---|---|---|---|
| `deploy_record_app` | Desde app_name | `app_name: ms-pagos` | `app_name: ms-pagos` | `extra_vars.json<br>app_name: ms-pagos` | `Sin vars: en el playbook.<br>El rol lee deploy_record_app<br>por su nombre, como llega.` | `app_name: ms-pagos<br>→ deploy_record_app: ms-pagos` | `deploy_record.start / .finish<br>deploy_record_app: ms-pagos<br>pasos 3 y 12` |
| `deploy_record_version` | Versión del paquete (URL) | `No es un campo del JSON.<br>Se deduce de la versión del paquete<br>(1.4.2 en artifact_url).` | `—` | `—` | `El playbook no la declara.` | `deploy_record_version: 1.4.2` | `deploy_record.start / .finish<br>deploy_record_version: 1.4.2<br>pasos 3 y 12` |
| `deploy_record_artifact_checksum` | Desde artifact_sha256 | `artifact_sha256: ab12cdef34567890abcdef1234567890abcdef1234567890abcdef1234567890` | `artifact_sha256: ab12cdef34567890abcdef1234567890abcdef1234567890abcdef1234567890` | `extra_vars.json<br>artifact_sha256: ab12cdef34567890abcdef1234567890abcdef1234567890abcdef1234567890` | `Sin vars: en el playbook.<br>El rol lee deploy_record_artifact_checksum<br>por su nombre, como llega.` | `deploy_record_artifact_checksum: ab12cdef34567890abcdef1234567890abcdef1234567890abcdef1234567890` | `deploy_record.start / .finish<br>deploy_record_artifact_checksum: ab12cdef34567890abcdef1234567890abcdef1234567890abcdef1234567890<br>pasos 3 y 12` |
| `deploy_record_strategy / stack / environment` | Defaults de la estrategia | `—` | `—` | `—` | `—` | `deploy_record_strategy: strategy_deploy_k8s<br>deploy_record_stack: openshift<br>deploy_record_environment: dev` | `deploy_record.start / .finish<br>deploy_record_strategy: strategy_deploy_k8s<br>deploy_record_stack: openshift<br>deploy_record_environment: dev<br>pasos 3 y 12` |
| `deploy_record_facts_dir / log_dir` | Defaults de la estrategia | `—` | `—` | `—` | `—` | `deploy_record_facts_dir: /etc/ansible/facts.d<br>deploy_record_log_dir: /var/log/despliegues` | `deploy_record.start / .finish<br>deploy_record_facts_dir: /etc/ansible/facts.d<br>deploy_record_log_dir: /var/log/despliegues<br>pasos 3 y 12` |
| `deploy_record_result` | Lo define el block / rescue | `—` | `—` | `—` | `—` | `ok si el block terminó bien;<br>failed si entró al rescue.` | `deploy_record.finish<br>deploy_record_result: ok  (o failed)<br>paso 12` |

Las rutas de esa tabla se detallan arriba, en `deploy_record`, operaciones start y finish: `deploy_record_facts_dir` es el directorio estándar de custom facts de Ansible; `deploy_record_log_dir` es nuestro y se puede cambiar.

Orden de prioridad, de más débil a más fuerte: valores propios del rol < `group_vars` < `host_vars` < extra_vars del Job Template < extra_vars del lanzamiento por API, que siempre ganan.

### Playbook e inventario

```yaml
# deploy_k8s.yml
---
- name: Desplegar manifiestos Kubernetes
  hosts: "{{ target }}"
  roles:
    - strategy_deploy_k8s
```

El playbook no declara `vars:` ni `vars_files:`. Cada valor llega con su nombre exacto desde la fuente que corresponda: el JSON del lanzamiento (extra_vars, la de mayor precedencia), `host_vars/<host>.yml` o `group_vars/<grupo>.yml` junto al inventario, o los valores propios del rol. Por eso las claves del JSON deben llamarse igual que las variables (mayúsculas, minúsculas y guiones bajos importan), el archivo de variables debe cargarse solo (un `vars.yml` suelto no se aplica) y `target` debe venir en el JSON. `k8s_manifest_kinds` es obligatoria; `k8s_restart_after_config` es opcional y, si falta, el rol la trata como `false`.

```yaml
# inventories/dev/hosts.yml (extracto)
all:
  children:
    k8s_api:
      hosts:
        ocp-dev-pagos:

# inventories/dev/host_vars/ocp-dev-pagos.yml
ansible_connection: local
cluster: ocp-dev
k8s_api_url: https://api.ocp-dev.example.com:6443
k8s_credential: aap-ocp-dev-pagos-sa      # solo el NOMBRE; el token vive en AAP o en el gestor de secretos

# inventories/dev/group_vars/k8s_api.yml
ansible_connection: local
k8s_validate_certs: true
```

El execution environment es la imagen donde corre el job: `ansible-core`, colecciones `kubernetes.core` y la de OpenShift que corresponda, librería Python `kubernetes`, el binario `oc` y la colección del gestor de secretos, si aplica. Ahí no se construyen imágenes de la aplicación.

## Varios microservicios y varios namespaces

La misma estrategia soporta un paquete con manifiestos de varios microservicios, incluso en namespaces distintos. `namespace` en el JSON es el valor por defecto; el `metadata.namespace` de un YAML gana. `k8s_ops.classify` agrupa por namespace y por kind; el apply sigue el mismo orden dentro de cada uno. `rollout_status` espera cada Deployment por separado.

Si un Deployment falla, el rescue revierte todos los objetos que se aplicaron en ese job, en orden inverso. La credencial del clúster necesita permisos en todos los namespaces del paquete; `k8s_ops.connect` lo valida antes de aplicar nada.

Recomendación: un job por microservicio cuando son independientes (la falla de uno no revierte a los demás y el registro queda limpio por aplicación) y un solo job cuando el release va coordinado.

## Falta confirmar

- Falta: campo `change_id` en `deploy_record`.
- Producto del registro de imágenes (Quay, Nexus, Artifactory o registro interno) y quién construye y publica la imagen (la herramienta de CI/CD, el orquestador de releases o un BuildConfig de OpenShift).
- Detalle de cómo la herramienta de CI/CD o el orquestador de releases llamará a la API de AAP (cuenta, red, orquestación del launch).
- Detalle del gestor de secretos (p. ej. CyberArk) y de la rotación del token.
- Versión de OpenShift y de AAP.
- Nombres reales de aplicaciones, namespaces, sitios, ventanas de cambio y convención de nombres de las credenciales.
