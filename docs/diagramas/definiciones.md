# Diagramas: strategy_deploy_k8s

Diseño para validar. Una sola estrategia, `strategy_deploy_k8s`, aún no existe en el lab: estas láminas muestran cómo se armaría a partir de roles atómicos ya existentes. Texto genérico para este repositorio.

Para revisar, abre `index.html` con doble clic y entra a la página [de estos diagramas](../estrategia-deploy-k8s.html); funciona sin internet. Las PNG sirven para una presentación.

## Cómo detecta el tipo de manifiesto

No hace falta una variable que diga "esto es un Deployment" o "esto es un ConfigMap".

La entrada es `k8s_manifests`: una lista de archivos, o la URL de un paquete que se baja con `file_ops.download`. Después de descargar, la estrategia abre cada YAML y lee el campo `kind`. Si el campo no existe, o el kind no está en la lista permitida (Secret, ConfigMap, Service, Deployment, StatefulSet, Route), el job falla ahí, antes de tocar el clúster.

El orden de apply lo fija la estrategia, no el orden de los archivos: Secret y ConfigMap, luego Service, después Deployment o StatefulSet, y al final Route. El rescue recorre esa lista al revés.

Otras variables: `image_tag` (opcional, cuando hay un Deployment) y `k8s_restart_after_config` (si solo cambian ConfigMap, reinicia el Deployment para que los pods tomen la configuración nueva).

## 1. Catálogo de roles atómicos

![Catálogo de roles atómicos](01-catalogo-roles-atomicos.png)

| Rol | Operación | Definición |
|---|---|---|
| `secrets_ops` | `read` | Resuelve secretos por nombre estándar y publica un fact normalizado, sin imprimir valores. |
| `file_ops` | `download` | Descarga el paquete o los manifiestos por HTTP(S) y exige su SHA-256. No se trae código desde Git. |
| `template_ops` | `render` | Renderiza las plantillas Jinja2 y deja los manifiestos YAML listos para aplicar. |
| `k8s_ops` | `connect` | Arma la sesión con el clúster y comprueba que responde y es del sabor declarado (OpenShift). |
| `k8s_ops` | `info` | Lee recursos sin cambiar nada. Guarda el estado actual de cada manifiesto para la vuelta atrás. |
| `k8s_ops` | `apply` | Aplica con server-side apply (field manager ansible). Cubre el `apply` y el `replace` de hoy. |
| `k8s_ops` | `rollout_status` | Espera a que un Deployment o StatefulSet termine. Solo si hubo cambio de carga de trabajo o un rollout restart. |
| `k8s_ops` | `rollback` | Vuelve un contenedor a la imagen anterior, por digest. Solo para carga de trabajo. |
| `deploy_record` | `start` | Marca el inicio y lee la versión anterior. |
| `deploy_record` | `finish` | Escribe el registro del resultado. Va en el `always`. |

La detección del kind, el orden y la decisión de rollout o restart las resuelve la propia estrategia, no un rol atómico.

**NUEVO:** el adaptador CyberArk (CCP o Conjur) de `secrets_ops`. La operación `read` ya existe; ese backend no.

## 2. strategy_deploy_k8s

![strategy_deploy_k8s](02-strategy-deploy-k8s.png)

**Preparación** (antes del `block`):

1. `secrets_ops` · `read` — token del ServiceAccount. Adaptador CyberArk: **nuevo**.
2. `k8s_ops` · `connect` — sesión con el clúster.
3. `deploy_record` · `start` — abre el registro.

**block**

4. `file_ops` · `download` — paquete o manifiestos, con SHA-256.
5. La estrategia valida el `kind` de cada YAML. Si falta o no está permitido, falla antes de tocar el clúster.
6. `template_ops` · `render`.
7. `k8s_ops` · `info` — guarda el estado actual de cada manifiesto.
8. `k8s_ops` · `apply` — en el orden Secret / ConfigMap → Service → Deployment / StatefulSet → Route.
9. Rollout restart del Deployment, solo si no hubo Deployment en la lista, sí cambió un ConfigMap y `k8s_restart_after_config` es true.
10. `k8s_ops` · `rollout_status` — solo si hubo carga de trabajo o un restart.

**rescue** (si falla), en orden inverso:

11. `k8s_ops.rollback` para Deployment o StatefulSet; `k8s_ops.apply` del estado anterior para ConfigMap y el resto.
12. `k8s_ops` · `rollout_status` si se revirtió una carga de trabajo.

**always**

13. `deploy_record` · `finish`.

## 3. Tres escenarios

![Tres escenarios](03-strategy-deploy-k8s-escenarios.png)

Los tres casos comparten la misma preparación y el mismo `always`. Cambia el `block` y el `rescue`.

**Caso A, solo el Deployment.** `apply` del Deployment y `rollout_status`. Si falla: `rollback` y otra vez `rollout_status`. No hace falta restart.

**Caso B, solo los ConfigMap.** `apply` de los dos ConfigMap, rollout restart del Deployment (si `k8s_restart_after_config` es true) y `rollout_status`. Si falla: reaplica los ConfigMap anteriores, reinicia de nuevo y espera.

**Caso C, ConfigMap y Deployment.** Aplica primero la configuración y después el Deployment. El rollout ocurre solo, sin restart. Si falla, revierte en orden inverso: primero el Deployment, luego los ConfigMap, y espera.

## Archivos

| Archivo | Para qué |
|---|---|
| `01-catalogo-roles-atomicos.svg` / `.png` | Lámina del catálogo. |
| `02-strategy-deploy-k8s.svg` / `.png` | Lámina de la estrategia única, con detección del kind. |
| `03-strategy-deploy-k8s-escenarios.svg` / `.png` | Lámina de los tres casos, lado a lado. |
| `01-catalogo-roles-atomicos.mmd`, `02-strategy-deploy-k8s.mmd`, `03-strategy-deploy-k8s-escenarios.mmd` | Fuentes Mermaid de las láminas. |
| `definiciones.md` | Definiciones y descripción de la estrategia. |

