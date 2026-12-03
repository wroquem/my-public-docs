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

El job template de AAP recibe el JSON de `extra_vars` (`target`, `app_name`, `namespace`, `artifact_url`, `artifact_sha256` y, si aplica, `k8s_manifests` y `k8s_restart_after_config`). El playbook `deploy_k8s.yml` llama a `strategy_deploy_k8s`.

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

- Propósito: listar los YAML del paquete (con `file_ops.find`; o solo los de `k8s_manifests`, si vino esa variable), leer el campo `kind` de cada documento y agruparlos.
- Soporta un YAML con varios documentos separados por `---`, con el filtro `from_yaml_all` de Ansible.
- Valida cada kind contra la lista permitida (Secret, ConfigMap, Service, Deployment, StatefulSet, Route). Si aparece otro, o falta `kind`, el job falla aquí, sin tocar el clúster.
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
3. `deploy_record.start`: abre el registro del despliegue.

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

12. `deploy_record.finish`: cierra el registro con OK o FALLÓ.

**Los tres escenarios** (lo que cambia es el contenido del paquete, que lo arma el CI; la única diferencia en el JSON es el flag, y solo importa en solo ConfigMap):

| Escenario | Paquete | JSON | Pasos del block |
|---|---|---|---|
| Solo Deployment | `deployment.yml` | Sin flag | 8 y 10 |
| Solo ConfigMap | `configmap.yml` | `k8s_restart_after_config: true` | 8, 9 si el flag está en `true`, 10 |
| ConfigMap y Deployment | Los dos | Sin flag | 8 (config primero) y 10, sin restart |

## JSON del Job Template

Obligatorios: `target` (alias del inventario; elige el clúster), `app_name`, `namespace`, `artifact_url` (`tar.gz` de manifiestos en un repositorio generic de Artifactory) y `artifact_sha256`. Opcionales: `k8s_manifests` (subconjunto del paquete; vacío = aplica todo) y `k8s_restart_after_config` (por defecto `false`; solo importa en solo ConfigMap).

Las credenciales nunca van en el JSON: salen de las Credentials de AAP o del gestor de secretos, vía `secrets_ops.read`, e inyectadas como variables de entorno o archivos.

**Solo ConfigMap**

```json
{
  "target": "ocp-dev-pagos",
  "app_name": "ms-pagos",
  "namespace": "pagos-dev",
  "artifact_url": "https://artifactory.example.com/generic/ms-pagos/1.4.3/manifests.tar.gz",
  "artifact_sha256": "c3d4e5f67890abcdef1234567890abcdef1234567890abcdef1234567890ab12",
  "k8s_restart_after_config": true
}
```

**Solo Deployment**

```json
{
  "target": "ocp-dev-pagos",
  "app_name": "ms-pagos",
  "namespace": "pagos-dev",
  "artifact_url": "https://artifactory.example.com/generic/ms-pagos/1.4.2/manifests.tar.gz",
  "artifact_sha256": "ab12cdef34567890abcdef1234567890abcdef1234567890abcdef1234567890"
}
```

**ConfigMap y Deployment**

```json
{
  "target": "ocp-dev-pagos",
  "app_name": "ms-pagos",
  "namespace": "pagos-dev",
  "artifact_url": "https://artifactory.example.com/generic/ms-pagos/1.5.0/manifests.tar.gz",
  "artifact_sha256": "e5f67890abcdef1234567890abcdef1234567890abcdef1234567890abcdef12"
}
```

## De capa en capa: cómo viajan las variables

El ejemplo sigue a `artifact_url`. Las demás variables del JSON recorren el mismo camino.

| Capa | Dónde vive | Cómo pasa a la siguiente |
|---|---|---|
| 1. Herramienta de release | `{"extra_vars": {"artifact_url": "https://…/manifests.tar.gz", …}}` | `POST /api/v2/job_templates/<id>/launch/` |
| 2. Job Template (AAP) | Queda guardada como las extra_vars del job | AAP arma el run y escribe esas variables en un archivo |
| 3. Execution Environment | Archivo `extra_vars.json` montado dentro del contenedor, junto al proyecto, el inventario y las credenciales | El EE no recibe variables: es el contenedor con las herramientas. AAP ejecuta `ansible-playbook deploy_k8s.yml -i <inventario> -e @extra_vars.json` |
| 4. Playbook `deploy_k8s.yml` | Variable global del run: `{{ artifact_url }}` | `hosts: "{{ target }}"` elige el clúster y llama a `strategy_deploy_k8s` |
| 5. Rol `strategy_deploy_k8s` | La misma `{{ artifact_url }}` (pisa defaults, `group_vars` y `host_vars`) | La pasa al atómico: `file_ops_url: "{{ artifact_url }}"` |
| 6. Rol atómico `file_ops.download` | `file_ops_url`, `file_ops_checksum` | Baja el paquete, verifica el hash y lo descomprime |

`target` se queda en la capa 4 para elegir el clúster. `app_name` termina en `deploy_record`, `namespace` en `k8s_ops` y `k8s_restart_after_config` en la decisión del paso 9.

Orden de prioridad, de más débil a más fuerte: defaults del rol < `group_vars` < `host_vars` < `vars` del playbook < extra_vars del Job Template, que siempre ganan.

### Playbook e inventario

```yaml
# deploy_k8s.yml
- name: Despliegue K8s
  hosts: "{{ target }}"
  gather_facts: false
  roles:
    - role: strategy_deploy_k8s
      vars:
        app_name: "{{ app_name }}"
        namespace: "{{ namespace }}"
        artifact_url: "{{ artifact_url }}"
        artifact_sha256: "{{ artifact_sha256 }}"
        k8s_manifests: "{{ k8s_manifests | default([]) }}"
        k8s_restart_after_config: "{{ k8s_restart_after_config | default(false) }}"
```

```yaml
# roles/strategy_deploy_k8s/defaults/main.yml
k8s_restart_after_config: false
k8s_manifests: []   # vacío = aplica todo el paquete
```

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
