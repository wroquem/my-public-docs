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
    JT[Job template: tag de imagen como parámetro]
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
  CI -.->|API launch + tag| JT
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

La estrategia `strategy_deploy_k8s` aplica los manifiestos YAML recibidos de forma idempotente. Consulta la [página de diagramas](estrategia-deploy-k8s.html) y los archivos de la [carpeta de diagramas](diagramas/).

La construcción de la imagen queda fuera de Ansible. La herramienta de CI/CD construye y publica la imagen en un registro; Ansible no construye imágenes ni hace `oc login` con usuario y contraseña. El job de AAP ejecuta la estrategia con los roles atómicos y recibe `image_tag` solo cuando corresponde a un Deployment.

La herramienta de CI/CD o el orquestador de releases se queda en: compilar, construir la imagen, publicarla en el registro y lanzar el job de AAP con el tag. El despliegue lo ejecuta AAP.

## Prerrequisitos

Antes de correr el primer job:

1. El administrador de OpenShift crea, en cada namespace a desplegar, un ServiceAccount con el rol `edit` (no se usa un usuario personal). Emite el token inicial (`oc create token --duration`) y lo entrega al equipo de automatización por un canal seguro.
2. Esa credencial inicial se carga en el gestor de secretos de la organización y se programa su rotación. AAP la consume por su nombre (credencial del job template o lookup del gestor). La conexión verifica el token vigente; no lo inventa en el momento del despliegue. `secrets_ops` resuelve secretos por nombre con una cadena de adaptadores: OpenBao (también válido para HashiCorp Vault), Ansible Vault e Infisical. El adaptador CyberArk es nuevo y se incorpora con el mismo patrón, sin cambiar el playbook.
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

Nombres y operaciones del Ansible Automation Toolkit. Cada rol hace una sola cosa y se combina por adaptadores (regla Lego). El rol `file_ops` (copia, descarga) se reutiliza en despliegues Linux por SSH; en OpenShift no hace falta copiar archivos a los nodos: los objetos se aplican por API. Si hay que bajar manifiestos a la máquina del EE, se usa `file_ops` operación `download`.

### secrets_ops, operación read

- Propósito: resolver un secreto por su nombre estándar, sin que el playbook sepa el backend.
- Entrada: nombres de los secretos y la cadena de gestores (`secrets_ops_backend` y, si aplica, respaldo).
- Salida: un fact normalizado con los valores, sin imprimirlos. Nunca se registra el secreto en log ni en `deploy_record`.
- Adaptadores incluidos: OpenBao (también válido para HashiCorp Vault), Ansible Vault e Infisical. El adaptador CyberArk es nuevo y se agrega con el mismo patrón, sin cambiar la estrategia.
- En este flujo cubre el token del ServiceAccount (si no lo inyecta ya la credencial del job template) y, si aplica, la credencial del repositorio de artefactos o del registro.

### preflight, operación window

- Propósito: detener el job si el destino tiene `despliegue_habilitado` en `no` (congelamiento de CAB o emergencia) o si se está fuera de `ventana_cambio`.
- Entrada: ventana, zona horaria del sitio y, si aplica, bandera de freeze.
- Salida: apto o fallo. Si falla, no se toca el clúster.

### k8s_ops, operación connect

- Propósito: armar la sesión con el clúster según su sabor (`openshift` en este diseño; el rol también cubre vanilla, EKS, AKS, GKE y OKE) y comprobar que la API responde. Sustituye un `oc login` con usuario y contraseña. Si el token es inválido (401) o no tiene permiso en el namespace (403), no se despliega.
- Entrada: `k8s_ops_cluster`, `k8s_ops_flavor`, `k8s_ops_api_url`, método de autenticación (token del ServiceAccount) y `k8s_validate_certs`. El token no se imprime.
- Salida: `k8s_ops_session` (sesión para las demás operaciones; nunca se imprime) y `k8s_ops_result` (clúster, sabor, versión).

### file_ops, operación download

- Propósito: si los manifiestos o la configuración no viven en el repo del playbook, bajarlos por HTTPS y exigir el checksum SHA-256. No se trae código desde Git. No se usa para bajar ni para construir la imagen: la imagen ya está en el registro, referenciada por tag.
- Entrada: `file_ops_url`, `file_ops_dest`, `file_ops_checksum` (SHA-256, obligatorio). Si hace falta autenticación, la credencial se resuelve antes con `secrets_ops`.
- Salida: archivo local en el EE. Si el checksum no coincide, se aborta.

### template_ops, operación render

- Propósito: renderizar los manifiestos recibidos con las variables del ambiente y, cuando corresponda, la imagen y el tag.
- Entrada: plantillas, variables de ambiente, `k8s_namespace`, nombre de la imagen en el registro, tag de versión y demás valores de configuración.
- Salida: manifiestos YAML listos para aplicar. El Deployment apunta a `registro.example.com/mi-app:tag`, no a una imagen construida en local.

### k8s_ops, operación info

- Propósito: leer los recursos sin modificarlos y guardar el estado actual de cada manifiesto para la vuelta atrás.
- Entrada: sesión, namespace y recursos a consultar.
- Salida: estado anterior de los recursos.

### k8s_ops, operación apply

- Propósito: aplicar los manifiestos en el orden de kind que fija la estrategia.
- Entrada: sesión de `connect` (`k8s_ops_connection`), `k8s_ops_namespace` y exactamente una fuente: `k8s_ops_src` (archivo), `k8s_ops_template` o `k8s_ops_definition`.
- Salida: resultado de la API (creado o actualizado). No espera el rollout; eso es `rollout_status`.
- Implementación: `kubernetes.core.k8s` con server-side apply y field manager `ansible` (`state: present` por defecto), que crea el objeto si no existe y lo actualiza si existe. Cubre en una sola operación el `apply` y el `replace` del patrón con `oc` (`replace` falla si el objeto no existe).
- La estrategia ordena los manifiestos por kind antes de aplicarlos.
- El `--loglevel=4` se reemplaza por la salida del job en AAP más `deploy_record`.
- Si los objetos los creó antes `oc` y hay conflicto de campos en la primera corrida, se puede usar `k8s_ops_force_conflicts: true` solo en esa migración.

Ejemplo de las dos aplicaciones de ConfigMap, en orden:

```yaml
- name: ConfigMap | Aplicar manifiestos
  ansible.builtin.include_role:
    name: k8s_ops
    tasks_from: apply
  vars:
    k8s_ops_connection: "{{ k8s_ops_session }}"
    k8s_ops_namespace: mi-namespace
    k8s_ops_src: "manifiestos/{{ item }}"
  loop:
    - configmap-aplicacion.yml
    - configmap-recursos.yml
```

### k8s_ops, operación rollout_status

- Propósito: esperar y confirmar que el Deployment o StatefulSet terminó su despliegue (réplicas disponibles; de forma opcional, que los pods corran la imagen con el digest esperado).
- Entrada: sesión, nombre de la carga de trabajo, namespace y tiempo máximo de espera.
- Salida: éxito o fallo del rollout. Si falla, la estrategia entra al `rescue`.

### k8s_ops, operación rollback

- Propósito: volver un contenedor del Deployment o StatefulSet a la imagen anterior (por digest) o a una revisión indicada.
- Entrada: sesión, nombre de la carga de trabajo, namespace y revisión o digest destino.
- Salida: resultado del rollback.

### deploy_record, operaciones start y finish

- Propósito: dejar trazabilidad de quién desplegó, qué aplicación, en qué destino, con qué tag y con qué resultado.
- Entrada: aplicación, entorno, destino, tag de imagen, CI, resultado, tiempos.
- Salida: `start` abre el registro al inicio; `finish` lo cierra en el `always`, haya ido bien o mal. No incluye secretos.

## Rol de estrategia

El rol `strategy_deploy_k8s` corre contra un destino del grupo `k8s_api` (conexión local). Las operaciones de `k8s_ops` reciben `k8s_ops_connection: "{{ k8s_ops_session }}"`.

La entrada principal `k8s_manifests` es una lista de archivos o un paquete que se baja con `file_ops.download`. La estrategia lee el campo `kind` de cada YAML; no hay una variable de tipo. Los kinds permitidos son Secret, ConfigMap, Service, Deployment, StatefulSet y Route. Si falta `kind` o no está permitido, el job falla antes de tocar el clúster. El orden de apply lo fija la estrategia, independientemente del orden de los archivos: Secret y ConfigMap, luego Service, después Deployment o StatefulSet y al final Route.

Las variables adicionales son `image_tag` (opcional, cuando hay un Deployment) y `k8s_restart_after_config` (permite reiniciar el Deployment si solo cambian ConfigMap).

Preparación, antes del `block`:

1. `secrets_ops` · `read`: obtiene el token del ServiceAccount; el adaptador CyberArk es nuevo.
2. `k8s_ops` · `connect`: abre la sesión.
3. `deploy_record` · `start`: abre el registro.

**block**

4. `file_ops` · `download`: descarga el paquete o manifiestos cuando corresponda, con SHA-256.
5. La estrategia valida el `kind` de cada YAML antes de tocar el clúster.
6. `template_ops` · `render`: prepara los manifiestos.
7. `k8s_ops` · `info`: guarda el estado actual.
8. `k8s_ops` · `apply`: aplica en el orden de kind indicado.
9. Rollout restart del Deployment solo si no hubo Deployment en la lista, cambió un ConfigMap y `k8s_restart_after_config` es true.
10. `k8s_ops` · `rollout_status` solo si hubo carga de trabajo o restart.

**rescue**, en orden inverso: `k8s_ops` · `rollback` para Deployment o StatefulSet y `k8s_ops` · `apply` del estado anterior para ConfigMap y el resto. Después, `k8s_ops` · `rollout_status` si se revirtió una carga de trabajo.

**always**: `deploy_record` · `finish` cierra el registro.

Los tres escenarios comparten preparación y `always`:

- **A, solo Deployment:** apply y rollout_status; ante fallo, rollback y rollout_status.
- **B, solo ConfigMap:** apply y, si corresponde, restart del Deployment y rollout_status. Ante fallo se reaplica el estado anterior y, si hubo restart, se reinicia y espera de nuevo.
- **C, ConfigMap y Deployment:** apply de configuración primero y Deployment después; el rollout es automático, sin restart. En rescue se revierte primero el Deployment, luego se aplica el ConfigMap anterior y se espera el rollout.

## Playbook, execution environment, job template y lanzamiento por la API de AAP

El playbook no tiene lógica: declara `hosts: k8s_api` (o el destino concreto, por ejemplo `ocp-prod-mi-app`), llama a la estrategia y recibe `k8s_manifests`, `image_tag` (opcional) y `k8s_restart_after_config`, además de la aplicación y el destino o ambiente.

El execution environment es la imagen donde corre el job: `ansible-core`, colecciones `kubernetes.core` y la de OpenShift que corresponda, librería Python `kubernetes` y el binario `oc`. Ahí no se construyen imágenes de la aplicación.

El job template en AAP une el playbook del repositorio, el EE, el inventario generado desde el Excel y las credenciales (Bearer Token de OpenShift y, si hace falta, la del repositorio de artefactos), ambas referenciadas por nombre desde el gestor de secretos. El job recibe `k8s_manifests`, `image_tag` (opcional) y `k8s_restart_after_config` como parámetros.

La herramienta de CI/CD o el orquestador de releases no ejecuta `oc` ni hace login. Cuando la imagen ya está en el registro, llama a la API de AAP:

`POST /api/v2/job_templates/<id>/launch/`

con `extra_vars` (aplicación, destino o ambiente, `k8s_manifests`, `image_tag` opcional y `k8s_restart_after_config`). AAP ejecuta el job, deja la auditoría y devuelve el identificador del job para que el orquestador lo siga.
