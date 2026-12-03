# Cómo implementar GitOps basado en Ansible con AAP

**Objetivo.** Demostrar que GitOps sí se puede implementar con Ansible sobre Ansible Automation Platform (AAP), y justificar por qué: al final del documento se verifica, principio por principio, que este diseño los cumple.

Este Markdown es el documento maestro. El HTML (`gitops-con-ansible.html`) sirve para explicar y sustentar la arquitectura. Los diagramas del HTML se pueden ampliar con la rueda del mouse, arrastrar y reiniciar con un botón. En este Markdown los mismos diagramas van en Mermaid.

La definición de GitOps (sección 1) no nombra herramientas. A partir de la sección 2 se describe el cómo: GitHub Enterprise como fuente de verdad, Ansible sobre AAP como motor, y las herramientas mínimas para cuatro frentes: servidores (físicos y VM), microservicios en Kubernetes (on-prem y nube), mobile (iOS y Android) y bases de datos (en memoria, relacionales, no relacionales, vectoriales y de grafos).

## Resumen

- GitOps se implementa con Ansible sobre AAP, cubriendo solo el despliegue en adelante. Los artefactos y las imágenes ya existen en el repositorio de artefactos y en el registry de imágenes; este diseño no los construye.
- GitHub Enterprise es la fuente de verdad del estado deseado. El flujo empieza cuando la versión a desplegar queda declarada en Git.
- El merge de un pull request revisado dispara el flujo: webhook de GitHub, Event-Driven Ansible y el Workflow del ambiente en AAP.
- AAP es el motor GitOps: sincroniza el proyecto desde Git, ejecuta la estrategia que corresponde, verifica, registra, emite la traza del despliegue y reporta el estado a GitHub.
- Cuatro estrategias con el mismo patrón de errores (start + lock, block, rescue, always) y adaptadores por sabor.
- Cada frente tiene su cadena de ejecución: Job Template, Execution Environment, playbook mínimo, rol strategy genérico y adaptadores por tecnología, apoyados en roles atómicos.
- Herramientas mínimas: GitHub Enterprise, HashiCorp Vault (secretos), HashiCorp Consul (configuración dinámica, alimentado por Ansible desde Git), AAP con EDA, un repositorio de artefactos, un registry de imágenes, y observabilidad con OpenTelemetry Collector más una plataforma licenciada a elegir. Las aplicaciones y Ansible emiten OTLP al Collector, **sin agentes propietarios**; el Collector exporta OTLP a la plataforma. Las cinco opciones (Dynatrace, Datadog, Splunk Observability Cloud, Elastic Observability y Grafana Cloud/Enterprise) ingieren de forma nativa las tres señales: métricas, logs y trazas.
- Un job programado en modo check y diff detecta deriva. El rollback es un `git revert`.

## 1. Qué es GitOps

GitOps es un modelo operativo en el que el estado deseado de un sistema (infraestructura, aplicaciones y configuración) se describe en un repositorio versionado, y un mecanismo automático lleva el sistema real a ese estado y lo mantiene ahí. Traslada a la operación la disciplina del desarrollo de software: control de versiones, revisión por pares, pruebas y trazabilidad.

### Alcance

- Cubre todo lo que se puede describir como estado deseado: versiones a desplegar, configuración por ambiente, manifiestos, inventarios, migraciones.
- Empieza en el despliegue: los artefactos inmutables y las imágenes ya están en el repositorio de artefactos o en el registry de imágenes. GitOps comienza cuando la versión a desplegar queda declarada en el repositorio. Este diseño no construye binarios.
- No es una herramienta ni un pipeline en particular. Es una forma de operar que se puede cumplir con distintos mecanismos.

### Principios

| # | Principio | Qué exige |
| --- | --- | --- |
| 1 | Declarativo | El estado deseado se expresa como datos (qué debe existir, en qué versión), no como una secuencia de comandos. |
| 2 | Versionado e inmutable | Cada cambio queda en un historial que no se reescribe: quién, cuándo y por qué. |
| 3 | Cambios solo por pull request | Ningún cambio llega al estado deseado sin revisión y validaciones. |
| 4 | Aplicación automática desde Git | Un cambio aprobado se aplica sin intervención manual. El sistema obtiene el estado desde Git, por sondeo o por evento. |
| 5 | Reconciliación continua y detección de deriva | Se compara el estado real contra el deseado de forma recurrente; la divergencia se alerta o se corrige. |
| 6 | Rollback por revert | Volver atrás es revertir un cambio en Git; el sistema converge de nuevo. |
| 7 | Auditabilidad | El historial de Git, las revisiones y el registro de ejecuciones responden quién cambió qué y cuándo. |

### Qué no es GitOps

- Ejecutar comandos a mano sobre el destino.
- Tener la verdad repartida entre variables de un pipeline, scripts y el estado vivo del servidor.
- Desplegar sin que el cambio quede en Git, o cambiar el destino sin que nadie se entere hasta el próximo despliegue.

## 2. Arquitectura de alto nivel

### 2.1 Alcance y fronteras

- Entra: todo desde el despliegue en adelante, operado por Ansible sobre AAP.
- Los artefactos y las imágenes ya existen en sus almacenes. Git declara la versión a desplegar (URL, etiqueta y sha256 o digest). El motor GitOps no construye binarios.
- Hay dos almacenes de binarios, ambos genéricos y sin amarrar a un producto:
  - Un **repositorio de artefactos** para paquetes de servidores (WAR, EAR, npm, contenido web, instaladores) y para binarios mobile (AAB, APK, IPA).
  - Un **registry de imágenes** para las imágenes de contenedor que consumen los clústeres Kubernetes.
- Los binarios nunca viven en Git: Git guarda la referencia (URL, etiqueta y sha256 o digest).

### 2.2 Herramientas mínimas

Los roles son genéricos (`secrets_ops`, `config_ops`, `metrics`, `logs`, `traces`, `alerting`). En secretos y configuración el adaptador queda fijo (Vault y Consul). En observabilidad el Collector es fijo y el exportador OTLP apunta a la plataforma licenciada que se elija.

| Función | Herramienta |
| --- | --- |
| Fuente de verdad | GitHub Enterprise: repositorio de estado deseado, repositorio de automatización, protección de ramas, revisión y checks |
| Disparo del despliegue | Webhook de GitHub hacia Event-Driven Ansible |
| Motor GitOps | Ansible Automation Platform, con EDA, Controller, Job Templates y Workflows por ambiente |
| Secretos | HashiCorp Vault, adaptador de `secrets_ops` |
| Configuración dinámica | HashiCorp Consul, adaptador de `config_ops`. Ansible publica en Consul el clave-valor que está en Git. Git sigue siendo la fuente de verdad |
| Artefactos de servidores y mobile | Repositorio de artefactos (genérico) |
| Imágenes de contenedor | Registry de imágenes (genérico) |
| Observabilidad | OpenTelemetry Collector (ingestión y exportación OTLP, sin agentes propietarios) más la plataforma licenciada que se elija. Las cinco cubren métricas, logs, trazas y alertas |

### 2.3 Componentes

| Componente | Responsabilidad |
| --- | --- |
| GitHub Enterprise, repo de estado deseado | Fuente de verdad: inventarios, variables por ambiente, versiones a desplegar, manifiestos, configuración de aplicaciones y migraciones de base de datos. Protección de ramas, revisión obligatoria y checks. |
| GitHub Enterprise, repo de automatización | Roles genéricos, adaptadores, playbooks y estrategias, versionados por tag. |
| Webhook de GitHub | Notifica el merge a Event-Driven Ansible. |
| Event-Driven Ansible (EDA) | Recibe el webhook y los eventos del entorno (alertas, deriva), decide qué ambiente y qué Workflow corresponde y lo lanza por la API. |
| AAP, proyectos | Sincronizan desde Git el repo de automatización y el de estado deseado en cada job. |
| AAP, Controller | Workflows por ambiente y un Job Template por frente (`jt-deploy-server`, `jt-deploy-k8s`, `jt-deploy-mobile`, `jt-deploy-database`). Aprobaciones, RBAC, API y auditoría. |
| Execution Environment (EE) | Imagen con las colecciones y herramientas del frente (`ee-deploy-server`, `ee-deploy-k8s` con `kubernetes.core`, `ee-deploy-mobile`, `ee-deploy-database`). Se puede usar un EE compartido; este diseño aísla uno por frente. El Controller lanza el job dentro de ese EE. |
| Playbooks | Uno por frente, mínimo: nombre, `hosts: "{{ target }}"` y el rol strategy. Sin redefinir variables. |
| Roles strategy | `strategy_deploy_server`, `strategy_deploy_k8s`, `strategy_deploy_mobile`, `strategy_deploy_database`. Orquestan el viaje de cada frente. |
| Adaptadores | Una pieza por tecnología (Tomcat, OpenShift, Android, motor relacional, etc.). La strategy no cambia. |
| Roles atómicos | Base compartida: `artifact_ops`, `service_ops`, `k8s_ops`, `secrets_ops`, `config_ops`, `deploy_record`, `health_check`. |
| `secrets_ops` | Rol genérico de secretos. Adaptador: HashiCorp Vault. |
| `config_ops` | Rol genérico de configuración. Fuente de verdad: archivos en Git. Adaptador: Consul, alimentado por Ansible. También entrega ConfigMaps montados como volumen y archivos renderizados con recarga en servidores físicos o VM. |
| `metrics`, `logs`, `traces`, `alerting` | Roles genéricos de observabilidad. El OpenTelemetry Collector es el punto único de ingestión: recibe OTLP de las aplicaciones (SDK o auto-instrumentación) y de Ansible, y exporta OTLP a la plataforma licenciada elegida, sin agentes propietarios. |
| Servicios de plataforma | GitHub Enterprise (fuente de verdad), Vault (secretos), Consul (configuración dinámica) y observabilidad (OpenTelemetry). Se despliegan y operan una vez por ambiente, no por aplicación. |
| `deploy_record` | Registro del resultado de cada despliegue y estado por nodo. Cada despliegue también emite un evento y una traza al Collector. |
| Repositorio de artefactos | Paquetes de servidores (WAR, EAR, npm, contenido web, instaladores), paquetes de manifiestos, binarios mobile (AAB, APK, IPA) y scripts de migración empaquetados. |
| Registry de imágenes | Imágenes de contenedor que consumen los clústeres Kubernetes, referenciadas por etiqueta y digest en el estado deseado. |
| Destinos | Servidores y VM, clústeres Kubernetes, canales de distribución mobile, motores de base de datos. |

### 2.4 Diagrama de arquitectura

<!-- diagrama: arquitectura -->
```mermaid
flowchart TB
  PR[Pull request revisado] --> GH[GitHub Enterprise: estado deseado]
  ART[(Repositorio de artefactos)]
  REG[(Registry de imágenes)]
  GH -- webhook --> EDA[Event-Driven Ansible]
  EDA --> WF[AAP: Workflow por ambiente]
  GH -. project sync .-> WF
  WF --> JT1[jt-deploy-server]
  WF --> JT2[jt-deploy-k8s]
  WF --> JT3[jt-deploy-mobile]
  WF --> JT4[jt-deploy-database]
  JT1 --> T[strategy_deploy_server]
  JT2 --> K[strategy_deploy_k8s]
  JT3 --> M[strategy_deploy_mobile]
  JT4 --> D[strategy_deploy_database]
  ART --> T
  ART --> K
  ART --> M
  ART --> D
  REG --> K
  T --> HS[Adaptador]
  HS --> S1[Adaptador Node.js/npm]
  HS --> S2[Adaptador Tomcat]
  HS --> S3[Adaptador Nginx]
  HS --> S4[Adaptador WAS]
  HS --> S5[Adaptador WebLogic]
  HS --> S6[Adaptador WildFly/JBoss]
  K --> HK[Adaptador]
  HK --> K1[Adaptador OpenShift]
  HK --> K2[Adaptador K8s OSS]
  HK --> K3[Adaptador EKS]
  HK --> K4[Adaptador AKS]
  HK --> K5[Adaptador GKE]
  HK --> K6[Adaptador OKE]
  M --> HM[Adaptador]
  HM --> M1[Adaptador Android]
  HM --> M2[Adaptador iOS]
  D --> HD[Adaptador]
  HD --> D1[Adaptador en memoria]
  HD --> D2[Adaptador relacional]
  HD --> D3[Adaptador no relacional]
  HD --> D4[Adaptador vectorial]
  HD --> D5[Adaptador de grafos]
  PS[Servicios de plataforma]
  GH -. fuente de verdad .-> PS
  PS --- SEC[Vault: secretos]
  PS --- CFG[Consul: config dinámica]
  PS --- OBS[OpenTelemetry Collector: OTLP, sin agentes propietarios]
  OBS --> PL[Plataforma licenciada a elegir: métricas, logs, trazas y alertas]
  S1 --> TG[Destinos]
  S2 --> TG
  S3 --> TG
  S4 --> TG
  S5 --> TG
  S6 --> TG
  K1 --> TG
  K2 --> TG
  K3 --> TG
  K4 --> TG
  K5 --> TG
  K6 --> TG
  M1 --> TG
  M2 --> TG
  D1 --> TG
  D2 --> TG
  D3 --> TG
  D4 --> TG
  D5 --> TG
  T -- evento y traza --> OBS
  K -- evento y traza --> OBS
  M -- evento y traza --> OBS
  D -- evento y traza --> OBS
  TG -- métricas, logs y trazas --> OBS
  TG -. job de deriva check/diff .-> WF
  WF -- commit status --> GH
  WF --> REC[Registro de despliegue]
```

### 2.5 Capa de ejecución

El Workflow del ambiente, lanzado por Event-Driven Ansible, no ejecuta la strategy a secas. Para cada frente hay una cadena completa, siempre igual:

Hay **un solo Job Template genérico por frente**. Por cada tecnología no se crea otro Job Template: solo un adaptador, apoyado en los roles atómicos.

1. **Job Template** en AAP (`jt-deploy-server`, `jt-deploy-k8s`, `jt-deploy-mobile`, `jt-deploy-database`). El Workflow del ambiente (dev, cert o prod, con su aprobación) lanza el que corresponde.
2. **Execution Environment.** El job corre dentro de una imagen EE con las colecciones y herramientas de ese frente. Este diseño usa un EE por frente (`ee-deploy-k8s` lleva `kubernetes.core`; los demás, las herramientas de su destino). También se puede usar un EE compartido.
3. **Playbook mínimo**, sin redefinir variables. Las variables salen de `group_vars`, `host_vars` y, si vienen, de `extra_vars` en el JSON. El `target` va en el JSON.

```yaml
- name: Desplegar en Kubernetes
  hosts: "{{ target }}"
  roles:
    - strategy_deploy_k8s
```

Los otros tres playbooks (`deploy_server.yml`, `deploy_mobile.yml`, `deploy_database.yml`) tienen la misma forma, cada uno con su rol strategy.
4. **Rol strategy genérico** (`strategy_deploy_server`, `strategy_deploy_k8s`, `strategy_deploy_mobile`, `strategy_deploy_database`). Orquesta el viaje: start + lock, block, rescue, always.
5. **Adaptador por tecnología.** Tomcat, Nginx, WAS, OpenShift, EKS, Android, un motor relacional: solo cambia la pieza que habla con el destino.
6. **Roles atómicos**, por debajo, reutilizables: `artifact_ops`, `service_ops`, `k8s_ops`, `secrets_ops`, `config_ops`, `deploy_record`, `health_check`.

<!-- diagrama: capa-ejecucion -->
```mermaid
flowchart TB
  EDA[Event-Driven Ansible] --> WF[Workflow del ambiente: dev, cert o prod]
  WF --> JT1[jt-deploy-server]
  WF --> JT2[jt-deploy-k8s]
  WF --> JT3[jt-deploy-mobile]
  WF --> JT4[jt-deploy-database]
  JT1 --> EE1[ee-deploy-server]
  JT2 --> EE2[ee-deploy-k8s]
  JT3 --> EE3[ee-deploy-mobile]
  JT4 --> EE4[ee-deploy-database]
  EE1 --> PB1[deploy_server.yml]
  EE2 --> PB2[deploy_k8s.yml]
  EE3 --> PB3[deploy_mobile.yml]
  EE4 --> PB4[deploy_database.yml]
  PB1 --> ST1[strategy_deploy_server]
  PB2 --> ST2[strategy_deploy_k8s]
  PB3 --> ST3[strategy_deploy_mobile]
  PB4 --> ST4[strategy_deploy_database]
  ST1 --> H1[Adaptador]
  H1 --> S1[Adaptador Node.js/npm]
  H1 --> S2[Adaptador Tomcat]
  H1 --> S3[Adaptador Nginx]
  H1 --> S4[Adaptador WAS]
  H1 --> S5[Adaptador WebLogic]
  H1 --> S6[Adaptador WildFly/JBoss]
  ST2 --> H2[Adaptador]
  H2 --> K1[Adaptador OpenShift]
  H2 --> K2[Adaptador K8s OSS]
  H2 --> K3[Adaptador EKS]
  H2 --> K4[Adaptador AKS]
  H2 --> K5[Adaptador GKE]
  H2 --> K6[Adaptador OKE]
  ST3 --> H3[Adaptador]
  H3 --> M1[Adaptador Android]
  H3 --> M2[Adaptador iOS]
  ST4 --> H4[Adaptador]
  H4 --> D1[Adaptador en memoria]
  H4 --> D2[Adaptador relacional]
  H4 --> D3[Adaptador no relacional]
  H4 --> D4[Adaptador vectorial]
  H4 --> D5[Adaptador de grafos]
  S1 --> AT[Roles atómicos: artifact_ops, service_ops, k8s_ops, secrets_ops, config_ops, deploy_record, health_check]
  S2 --> AT
  S3 --> AT
  S4 --> AT
  S5 --> AT
  S6 --> AT
  K1 --> AT
  K2 --> AT
  K3 --> AT
  K4 --> AT
  K5 --> AT
  K6 --> AT
  M1 --> AT
  M2 --> AT
  D1 --> AT
  D2 --> AT
  D3 --> AT
  D4 --> AT
  D5 --> AT
```

| Frente | Job Template | Execution Environment | Playbook | Strategy | Adaptadores |
| --- | --- | --- | --- | --- | --- |
| Servidores (físicos y VM) | `jt-deploy-server` | `ee-deploy-server` | `deploy_server.yml` | `strategy_deploy_server` | Adaptador Node.js/npm, Adaptador Tomcat, Adaptador Nginx, Adaptador WAS, Adaptador WebLogic, Adaptador WildFly/JBoss |
| Kubernetes | `jt-deploy-k8s` | `ee-deploy-k8s` (`kubernetes.core`) | `deploy_k8s.yml` | `strategy_deploy_k8s` | Adaptador OpenShift, Adaptador K8s OSS, Adaptador EKS, Adaptador AKS, Adaptador GKE, Adaptador OKE |
| Mobile | `jt-deploy-mobile` | `ee-deploy-mobile` | `deploy_mobile.yml` | `strategy_deploy_mobile` | Adaptador Android, Adaptador iOS |
| Bases de datos | `jt-deploy-database` | `ee-deploy-database` | `deploy_database.yml` | `strategy_deploy_database` | Adaptador en memoria, Adaptador relacional, Adaptador no relacional, Adaptador vectorial, Adaptador de grafos |

### 2.6 Estado deseado en Git

El estado deseado vive en un repositorio con una carpeta por ambiente (`envs/dev`, `envs/cert`, `envs/prod`) sobre la rama `main`, que está protegida. La promoción entre ambientes es un PR que lleva la misma versión a la carpeta del ambiente destino.

```text
estado-deseado/
  envs/
    dev/ | cert/ | prod/
      inventory/                 inventarios del ambiente
      group_vars/ host_vars/     variables por ambiente
      apps/<app>/
        version.yml              artifact_url + sha256 de la versión a desplegar
        config/                  configuración de la aplicación (archivos por ambiente, sin credenciales)
        manifests-kinds.yml      k8s_manifest_kinds declarados (si es Kubernetes)
      db/<base>/
        migrations/              migraciones versionadas
        version.yml
```

Los valores sensibles no se guardan en Git: los archivos de configuración solo llevan la referencia al secreto en Vault. Ansible toma lo que está en `config/` y lo publica en Consul.

### 2.7 Promoción y aprobaciones

1. El PR cambia `envs/dev/...`. Al hacer merge, el flujo despliega en dev.
2. Si dev queda sano, un PR promueve la misma versión a `envs/cert/...`. Al hacer merge, el Workflow de cert exige una aprobación en AAP antes de ejecutar.
3. Igual para `envs/prod/...`, con aprobadores distintos y ventana de cambio.
4. El mismo artefacto (mismo sha256) recorre los tres ambientes; solo cambian las variables.

### 2.8 Webhooks y Event-Driven Ansible

- El webhook de GitHub es obligatorio: el merge a `main` llega a EDA.
- El rulebook lee la rama y las rutas modificadas del evento para saber qué ambiente y qué estrategia tocar, y lanza el Workflow que corresponde por la API de AAP.
- EDA también recibe eventos del entorno (por ejemplo una alerta o una deriva detectada) y lanza el Job Template de reconciliación o de aviso.
- Si el webhook de GitHub no llegara a AAP, el mismo Workflow se lanza por la API de AAP o por el job programado.

### 2.9 Secretos y configuración de aplicaciones

**Servicios de plataforma.** Se operan con la misma práctica GitOps, uno por ambiente (salvo GitHub Enterprise, que es transversal):

| Servicio | Herramienta | Obligatorio |
| --- | --- | --- |
| Fuente de verdad | GitHub Enterprise | Sí |
| Secretos | HashiCorp Vault | Sí |
| Configuración dinámica | HashiCorp Consul, alimentado por Ansible desde Git | Sí |
| Observabilidad | OpenTelemetry Collector (OTLP, sin agentes propietarios) más la plataforma licenciada elegida | Sí |

**Secretos.** El rol genérico `secrets_ops` entrega los valores sensibles. El adaptador es HashiCorp Vault. Regla fija: el usuario y la clave de una aplicación nunca están en archivos de configuración ni dentro del proyecto; Git guarda solo la referencia. Las aplicaciones, Java y las que no lo son, leen Vault al arrancar, con el cliente que corresponda. Las credenciales de AAP hacia los destinos y el token para reportar estado a GitHub también salen de Vault.

**Configuración de aplicaciones.** Es externalizada y dinámica: se puede cambiar sin redeploy. La fuente de verdad son los archivos de configuración en Git, por ambiente y por aplicación, revisados por PR. Nadie edita valores a mano en Consul como si Consul fuera la fuente. El adaptador de `config_ops` es HashiCorp Consul:

1. Ansible lee los archivos de `config/` del ambiente, resuelve las referencias a secretos con `secrets_ops` y publica el clave-valor en Consul.
2. Las aplicaciones, Java y las que no lo son, leen Consul al arrancar y vigilan los cambios para refrescar en caliente, sin redeploy.
3. Un merge a `main` en la carpeta de configuración basta: Ansible actualiza Consul y las instancias toman el valor nuevo.

`config_ops` también entrega la configuración al destino:

- **ConfigMaps montados como volumen** en Kubernetes. El volumen se actualiza dentro del pod. Si la aplicación no recarga sola los archivos, hay un reinicio controlado (rollout restart).
- **Archivos renderizados en servidores físicos o VM**, con recarga del servicio. El caso típico es un `reload` de Nginx, que no corta tráfico.

### 2.10 Observabilidad

La observabilidad es un servicio de plataforma compartido por las cuatro estrategias. OpenTelemetry declara tres señales: **métricas**, **logs** y **trazas**. El protocolo de intercambio es OTLP, **sin agentes propietarios**.

El flujo es siempre el mismo:

1. Las aplicaciones se instrumentan con el SDK o la auto-instrumentación de OpenTelemetry y emiten OTLP hacia el OpenTelemetry Collector.
2. Cada job de Ansible emite al Collector, también por OTLP, el evento y la traza del despliegue.
3. Ansible despliega y configura el Collector, que es el punto único de ingestión.
4. El Collector exporta OTLP a la plataforma licenciada que se elija.

No se instalan agentes propietarios. La instrumentación es el SDK o la auto-instrumentación de OpenTelemetry, y el intercambio es solo OTLP: de las aplicaciones y de Ansible al Collector, y del Collector a la plataforma.

Los roles son `metrics`, `logs`, `traces` y `alerting`. La configuración del Collector y del exportador OTLP vive en Git, revisada por PR. El cliente elige una de las plataformas siguientes. Las cinco, según su documentación, aceptan ingestión nativa OTLP de métricas, logs y trazas, y tienen alertas nativas sobre esos datos. Así las tres señales y las alertas quedan en un solo producto; el rol `alerting` apunta a esa misma plataforma.

| Plataforma licenciada | Ingesta OTLP nativa | Métricas | Logs | Trazas | Alertas |
| --- | --- | --- | --- | --- | --- |
| Dynatrace | Sí | Sí | Sí | Sí | Sí |
| Datadog | Sí | Sí | Sí | Sí | Sí |
| Splunk Observability Cloud | Sí | Sí | Sí | Sí | Sí |
| Elastic Observability | Sí | Sí | Sí | Sí | Sí |
| Grafana Cloud / Grafana Enterprise | Sí | Sí | Sí | Sí | Sí |

### 2.11 Herramientas mínimas por frente

La plataforma de la sección 2.2 es común a los cuatro frentes. Esta tabla suma lo específico de cada uno.

| Frente | Qué cubre | Qué se suma a la plataforma |
| --- | --- | --- |
| Servidores (físicos y VM) | Node.js/npm, Tomcat, Nginx, WAS (WebSphere), WildFly/JBoss, WebLogic, sobre servidores físicos o VM | Un adaptador por runtime; descarga del artefacto con checksum; archivos de configuración renderizados y recarga del servicio; la aplicación lee Consul en caliente; secretos en Vault |
| Kubernetes on-prem | OpenShift (también en instancias propias), Kubernetes open source y otras distribuciones | `strategy_deploy_k8s`; manifiestos desde el repositorio de artefactos; imágenes desde el registry; adaptador de autenticación del clúster; ConfigMaps montados como volumen; la aplicación lee Consul; secretos en Vault |
| Kubernetes en la nube | EKS, AKS, GKE, OKE | Lo mismo, con el adaptador de identidad de cada proveedor |
| Mobile Android | Binarios firmados AAB o APK, publicados en un canal de distribución | Adaptador de publicación al canal; credenciales de publicación en Vault |
| Mobile iOS | Binario firmado IPA, publicado en un canal de distribución | Adaptador de publicación al canal; credenciales de publicación en Vault |
| Bases de datos en memoria | Un adaptador por motor de datos en memoria | Migraciones versionadas desde Git; backup o snapshot previo; credenciales en Vault |
| Bases de datos relacionales | Un adaptador por motor relacional | Igual que el anterior |
| Bases de datos no relacionales | Un adaptador por motor de documentos, columnas o clave-valor | Igual que el anterior |
| Bases de datos vectoriales | Un adaptador por motor vectorial | Igual que el anterior |
| Bases de datos de grafos | Un adaptador por motor de grafos | Igual que el anterior |

En todos los frentes la observabilidad es la misma: OpenTelemetry Collector (OTLP, sin agentes propietarios) más la plataforma licenciada que se elija, que cubre métricas, logs, trazas y alertas.

### 2.12 Detección de deriva

- Un job programado ejecuta las estrategias en modo check y diff contra el estado deseado de Git y genera el reporte de diferencias.
- Dev reconcilia automáticamente: vuelve a aplicar el estado de Git.
- Cert y prod solo alertan (issue en GitHub y notificación) y la corrección pasa por un Workflow con aprobación.
- Es reconciliación periódica y por eventos, no un controlador permanente dentro del destino. Hay un job programado por ambiente, con la cadencia habitual de operación de cada uno.

### 2.13 Rollback

- El rollback es un `git revert` del cambio en el estado deseado, por PR. El merge dispara el mismo flujo y el ambiente converge a la versión anterior.
- Dentro de un despliegue fallido, el bloque `rescue` de la estrategia vuelve de inmediato a la versión previa, sin esperar el PR. Después el estado de Git se corrige con el revert para que Git y el destino coincidan.

### 2.14 Registro y reporte a GitHub

- `deploy_record` guarda por nodo y aplicación la versión, el estado y el checksum del artefacto, y una línea de registro por despliegue.
- El historial de jobs de AAP es el registro de auditoría.
- Cada despliegue emite además un evento y una traza al OpenTelemetry Collector, para que quede en las tres señales junto con lo que emiten las aplicaciones.
- Al final de cada Workflow, un nodo reporta a GitHub: commit status en el merge y comentario en el PR con el resultado y el enlace al job.

## 3. Las cuatro estrategias

Principio Lego: roles genéricos reutilizables y un adaptador por sabor. La estrategia no cambia; cambia la pieza que habla con el destino.

Patrón común de errores en las cuatro:

1. **start + lock**: valida entradas, toma el bloqueo del destino (un despliegue a la vez) y abre el registro.
2. **block**: los pasos del despliegue.
3. **rescue**: si algo falla, vuelve a la versión anterior.
4. **always**: registra el resultado, emite el evento y la traza al Collector, y libera el bloqueo, haya funcionado o no.

Roles transversales en todas: `secrets_ops`, `config_ops`, `deploy_record`, y los de observabilidad (`metrics`, `logs`, `traces`, `alerting`).

### 3.1 Servidores (físicos y VM)

Artefactos del repositorio de artefactos hacia servidores físicos o VM. Un solo Job Template (`jt-deploy-server`); por tecnología solo cambia el adaptador.

<!-- diagrama: servidores -->
```mermaid
flowchart TB
  A[start + lock] --> B[Descarga + checksum] --> C[Stop / drain] --> D[Copia / reemplazo] --> E[Configuración] --> F[Start] --> G[Health check]
  G -. falla .-> R[rescue: versión anterior]
  G --> H[Adaptador]
  H --> S1[Adaptador Node.js/npm]
  H --> S2[Adaptador Tomcat]
  H --> S3[Adaptador Nginx]
  H --> S4[Adaptador WAS]
  H --> S5[Adaptador WebLogic]
  H --> S6[Adaptador WildFly/JBoss]
```

| Adaptador | Qué despliega |
| --- | --- |
| Adaptador Node.js/npm | Aplicaciones Node.js, paquetes npm, servicio gestionado por el sistema |
| Adaptador Tomcat | WAR en el contenedor de servlets |
| Adaptador Nginx | Contenido estático y configuración del servidor web |
| Adaptador WAS | WAR y EAR en WebSphere |
| Adaptador WildFly/JBoss | WAR y EAR |
| Adaptador WebLogic | WAR y EAR |

Flujo: descarga y verifica el checksum, detiene o saca del balanceo (drain), copia o reemplaza el artefacto conservando el anterior, aplica la configuración con `config_ops` (publica en Consul, entrega archivos y recarga el servicio), arranca, ejecuta el health check. Si falla, `rescue` restaura la versión anterior y la arranca.

### 3.2 Microservicios en Kubernetes

Base: `strategy_deploy_k8s`.

<!-- diagrama: kubernetes -->
```mermaid
flowchart TB
  A[start + lock] --> B[Descarga paquete URL + sha256] --> C[Clasificar kinds] --> D[Validar k8s_manifest_kinds] --> E[Apply] --> F[Esperar rollout] --> G[Verificar]
  G -. falla .-> R[rescue: rollback]
  G --> H[Adaptador]
  H --> K1[Adaptador OpenShift]
  H --> K2[Adaptador K8s OSS]
  H --> K3[Adaptador EKS]
  H --> K4[Adaptador AKS]
  H --> K5[Adaptador GKE]
  H --> K6[Adaptador OKE]
```

| Familia | Adaptadores |
| --- | --- |
| On-prem | OpenShift (incluido en instancias propias), Kubernetes open source y otras distribuciones |
| Nube | EKS, AKS, GKE, OKE |

Flujo:

- El paquete `manifests.tar.gz` viene del repositorio de artefactos por URL y sha256. Las imágenes que declaran esos manifiestos se descargan del registry de imágenes, por etiqueta y digest.
- `classify` lee todos los documentos de todos los archivos y los agrupa por kind; los nombres de archivo no importan.
- `k8s_manifest_kinds` se declara fuera del paquete. Si un kind declarado no viene en el paquete, el job falla antes de tocar el clúster. Si vienen kinds extra, se aplican y se emite una advertencia. Los kinds deben estar en el catálogo permitido.
- Aplica, espera el rollout y verifica. Si solo cambia la configuración, un reinicio controlado (`k8s_restart_after_config`) hace que los pods la tomen.
- Si falla, `rescue` hace rollback a la revisión anterior.
- La configuración viaja como ConfigMap dentro del paquete y se monta como volumen; si la aplicación no recarga sola, un reinicio controlado la aplica. Las aplicaciones, Java y las que no lo son, leen además la configuración dinámica de Consul. Los valores sensibles salen siempre de Vault.

El adaptador define cómo se autentica y qué cliente usa (por ejemplo `oc` en OpenShift o el proveedor de identidad de cada nube); el flujo es el mismo.

### 3.3 Mobile

Binarios firmados del repositorio de artefactos hacia el canal de distribución.

<!-- diagrama: mobile -->
```mermaid
flowchart TB
  A[start + lock] --> B[Descarga binario firmado] --> C[Valida firma y checksum] --> D[Publica en el canal] --> E[Verifica procesamiento] --> F[Promueve el release]
  F -. falla .-> R[rescue: retira y restablece]
  F --> H[Adaptador]
  H --> M1[Adaptador Android]
  H --> M2[Adaptador iOS]
```

| Plataforma | Binario | Destinos de distribución (genéricos) |
| --- | --- | --- |
| Android | AAB, APK | Tienda pública, distribución interna, MDM |
| iOS | IPA | Tienda pública, distribución interna, MDM |

Flujo: descarga el binario ya firmado del repositorio de artefactos, valida firma y checksum, y el adaptador lo publica en el destino declarado en el estado deseado: tienda pública, distribución interna o MDM. Dev usa un canal interno de pruebas; prod, el canal definitivo. Ansible no guarda las claves de firma. Si falla, `rescue` retira el release publicado o lo pausa y deja la versión anterior vigente.

### 3.4 Bases de datos

Cambios de esquema, objetos, migraciones versionadas y configuración.

<!-- diagrama: bases-de-datos -->
```mermaid
flowchart TB
  A[start + lock] --> B[Backup / snapshot] --> C[Valida migraciones] --> D[Aplica migraciones] --> E[Valida esquema y datos] --> F[Registra versión]
  F -. falla .-> R[rescue: restaura o migración compensatoria]
  F --> H[Adaptador]
  H --> D1[Adaptador en memoria]
  H --> D2[Adaptador relacional]
  H --> D3[Adaptador no relacional]
  H --> D4[Adaptador vectorial]
  H --> D5[Adaptador de grafos]
```

| Familia | Adaptadores por motor |
| --- | --- |
| En memoria | Un adaptador por motor de datos en memoria |
| Relacionales | Un adaptador por motor relacional |
| No relacionales | Un adaptador por motor de documentos, columnas o clave-valor |
| Vectoriales | Un adaptador por motor vectorial |
| Grafos | Un adaptador por motor de grafos |

Flujo: antes de tocar nada, backup o snapshot; valida que las migraciones sean consecutivas y que la versión actual de la base sea la esperada; aplica las migraciones en orden; valida esquema y datos; registra la versión. Si falla, `rescue` restaura el snapshot o aplica la migración compensatoria definida junto con cada migración. Las migraciones son hacia adelante y cada una trae su compensación.

## 4. El viaje de un despliegue

Los cuatro frentes comparten el mismo arranque y el mismo cierre. Lo que cambia es el tramo del medio: de dónde sale el binario y en qué destino queda. Si algo falla dentro del job, el bloque `rescue` vuelve a la versión anterior sin esperar un PR. Después se corrige Git con un `git revert` para que el estado deseado y el destino coincidan.

### Arranque común

1. El artefacto o la imagen ya está en el repositorio de artefactos o en el registry de imágenes, y el PR declara esa versión en el estado deseado.
2. El PR se revisa, pasa los checks y se hace merge a `main`.
3. El webhook de GitHub llega a Event-Driven Ansible. El rulebook lee la rama y las rutas tocadas, y lanza por la API el Workflow del ambiente.
4. AAP sincroniza el proyecto desde Git (automatización y estado deseado). Si el ambiente exige aprobación, el Workflow espera.
5. Arranca el Job Template de la estrategia: `start + lock`. `secrets_ops` obtiene de Vault lo necesario. `config_ops` publica en Consul el clave-valor que está en Git.

### Cierre común

1. Se verifica el resultado (health check, rollout, procesamiento del canal o validación de esquema).
2. `always` registra en `deploy_record`, emite el evento y la traza de despliegue al OpenTelemetry Collector y libera el lock.
3. Un nodo del Workflow reporta a GitHub: commit status y comentario en el PR, con el enlace al job.
4. Más adelante, el job programado de deriva compara el destino contra Git (check y diff): en dev reconcilia; en cert y prod alerta y pide aprobación.

### 4.1 Viaje de servidores: del merge al servidor

<!-- diagrama: viaje-servidores -->
```mermaid
flowchart LR
  A[Merge y webhook] --> B[AAP sincroniza Git]
  B --> C[Vault y Consul]
  C --> D[Descarga del repositorio de artefactos]
  D --> E[Stop o drain]
  E --> F[Copia y recarga]
  F --> G[Health check]
  G --> H[Registro, traza y status en GitHub]
  G -. falla .-> R[Rescue: versión anterior]
```

Después del arranque común, la estrategia de servidores baja el paquete del repositorio de artefactos (URL y sha256), detiene o saca del balanceo el nodo, reemplaza el artefacto conservando el anterior, entrega los archivos de configuración y recarga el servicio (por ejemplo un `reload` de Nginx). La aplicación, además, lee Consul en caliente. Arranca y pasa el health check. El cierre común deja el registro, la traza y el estado en GitHub.

Si el health check falla, `rescue` restaura el artefacto anterior y lo arranca. El destino no queda a medias.

Sirve igual para Node/NPM, Tomcat, Nginx, WAS, WildFly/JBoss y WebLogic: solo cambia el adaptador.

### 4.2 Viaje Kubernetes: del merge al clúster

<!-- diagrama: viaje-kubernetes -->
```mermaid
flowchart LR
  A[Merge y webhook] --> B[AAP sincroniza Git]
  B --> C[Vault y Consul]
  C --> D[Paquete de manifiestos]
  D --> E[Classify y k8s_manifest_kinds]
  E --> F[Apply y rollout]
  F --> G[El clúster baja la imagen del registry]
  G --> H[Verificar]
  H --> I[Registro, traza y status en GitHub]
  H -. falla .-> R[Rescue: rollback]
```

Después del arranque común, `strategy_deploy_k8s` descarga `manifests.tar.gz` del repositorio de artefactos y verifica el sha256. `classify` agrupa los documentos por kind. Se validan los `k8s_manifest_kinds` declarados: si no está uno de los kinds declarados, el job falla antes de tocar el clúster; si vienen kinds de más, se aplican con una advertencia. Se aplica y se espera el rollout. El clúster baja la imagen del registry de imágenes, según el digest declarado. Los ConfigMaps van montados como volumen; la aplicación también puede leer Consul. El cierre común deja el registro, la traza y el estado en GitHub.

Si el rollout no queda sano, `rescue` vuelve a la revisión anterior. El adaptador (OpenShift, Kubernetes open source, EKS, AKS, GKE u OKE) solo cambia la autenticación; el viaje es el mismo.

### 4.3 Viaje mobile: del merge al canal de distribución

<!-- diagrama: viaje-mobile -->
```mermaid
flowchart LR
  A[Merge y webhook] --> B[AAP sincroniza Git]
  B --> C[Credenciales desde Vault]
  C --> D[Binario firmado del repositorio de artefactos]
  D --> E[Valida firma y checksum]
  E --> F[Publica en el canal]
  F --> G[Verifica y promueve]
  G --> H[Registro, traza y status en GitHub]
  G -. falla .-> R[Rescue: retira o pausa]
```

Después del arranque común, la estrategia mobile baja el binario ya firmado (AAB, APK o IPA) del repositorio de artefactos, valida la firma y el checksum, y el adaptador lo publica en el destino declarado en Git: tienda pública, distribución interna o MDM. Espera a que el canal lo procese y promueve el release. Ansible no guarda las claves de firma. El cierre común deja el registro, la traza y el estado en GitHub.

Si la publicación o el procesamiento fallan, `rescue` retira o pausa el release y deja vigente la versión anterior.

### 4.4 Viaje de bases de datos: del merge al motor

<!-- diagrama: viaje-bases -->
```mermaid
flowchart LR
  A[Merge y webhook] --> B[AAP sincroniza Git]
  B --> C[Credenciales desde Vault]
  C --> D[Backup o snapshot]
  D --> E[Valida migraciones]
  E --> F[Aplica en orden]
  F --> G[Valida esquema y datos]
  G --> H[Registro, traza y status en GitHub]
  G -. falla .-> R[Rescue: restaura o compensación]
```

Después del arranque común, la estrategia de bases de datos toma las migraciones versionadas que están en Git, obtiene las credenciales de Vault, hace backup o snapshot, valida que las migraciones sean consecutivas y que la versión actual sea la esperada, las aplica en orden y valida esquema y datos. El cierre común deja el registro, la traza y el estado en GitHub.

Si algo falla, `rescue` restaura el snapshot o aplica la migración compensatoria que viaja con cada migración. El adaptador cambia según la familia (en memoria, relacional, no relacional, vectorial o de grafos); el viaje es el mismo.

## 5. Ciclo de vida de un cambio

<!-- diagrama: ciclo -->
```mermaid
sequenceDiagram
  participant E as Equipo
  participant G as GitHub Enterprise
  participant A as AAP + EDA
  participant S as Estrategia
  participant D as Destinos
  participant R as Registro y Collector
  E->>G: PR con el cambio de estado deseado
  G->>G: Checks y revisión
  E->>G: Merge a main
  G->>A: Webhook
  A->>G: Project sync
  A->>A: Workflow del ambiente y aprobación
  A->>S: Lanza el Job Template
  S->>D: start + lock, block (aplica)
  S->>D: Verificación
  D-->>S: Resultado (si falla: rescue)
  S->>R: deploy_record, evento y traza al Collector
  A->>G: Commit status y comentario en el PR
  loop Job de deriva programado
    A->>D: check + diff
    A->>G: Alerta (cert, prod) o reconcilia (dev)
  end
```

Lectura del ciclo:

1. El equipo propone el cambio por PR (el artefacto o la imagen ya está en su almacén). Los checks y la revisión lo validan.
2. El merge a `main` dispara el webhook; EDA lo enruta al Workflow del ambiente.
3. AAP sincroniza el proyecto, pide la aprobación si el ambiente la exige y lanza la estrategia.
4. La estrategia aplica, verifica y, si falla, vuelve a la versión anterior.
5. El resultado se registra, se emite un evento y una traza al Collector, y se reporta a GitHub.
6. El job de deriva repite la comparación con Git de forma recurrente.
7. Para volver atrás: `git revert` por PR y el ciclo se repite.

## 6. Visibilidad del despliegue con `deploy_record`

`deploy_record` corre en el `always` de cada strategy. Escribe una línea JSON (fact local y registro) y emite ese evento por OTLP al OpenTelemetry Collector. El Collector lo exporta por OTLP a la plataforma de observabilidad que elija el cliente, donde se arma el reporte y el dashboard. Los secretos nunca van en el registro: solo, si aplica, `secretos_origen` (qué gestor resolvió cada secreto, no el valor).

Campos de la línea JSON: `run_id`, `app`, `stack`, `version`, `artifact_checksum`, `estrategia`, `entorno`, `usuario`, `control_node`, `inicio`, `fin`, `resultado` (`ok`, `fallido`, `rollback`, `rollback_fallido`), `version_anterior` y `estado_nodo` (`consistente` o `incierto`). La duración se calcula con `inicio` y `fin` (el registro los guarda en UTC). En el dashboard también se ven, como señales complementarias por OTLP, el resultado de `health_check` y el estado del job de deriva.

Las visualizaciones usan **datos de ejemplo**, marcados como tales, para que se vea a simple vista el seguimiento de un despliegue. No son de un ambiente real.

<!-- diagrama: visibilidad-flujo -->
```mermaid
flowchart LR
  DR[deploy_record] -->|OTLP| COL[OpenTelemetry Collector]
  COL -->|OTLP| PL[Plataforma de observabilidad elegida]
  PL --> DB[Dashboard del despliegue]
```

### 6.1 Servidores

Maqueta del frente de servidores (`catalogo-web`, `strategy_deploy_server`), con el mismo artefacto recorriendo dev, aprobación, cert, aprobación y prod, y el desglose por adaptador (Tomcat, Nginx, WildFly/JBoss, Node.js/npm, WebLogic, WAS).

<!-- diagrama: dashboard-servidores -->
```mermaid
flowchart LR
  D[dev: catalogo-web 1.4.2 ok] --> A1[aprobación]
  A1 --> C[cert: 1.4.2 ok]
  C --> A2[aprobación]
  A2 --> P[prod: 1.4.2 ok]
```

![Dashboard de servidores, datos de ejemplo](img/dashboard-servidores.png)

### 6.2 Kubernetes

Maqueta del frente Kubernetes (`inventario-api`, `strategy_deploy_k8s`), con adaptadores OpenShift, EKS, AKS, GKE, K8s OSS y OKE.

<!-- diagrama: dashboard-kubernetes -->
```mermaid
flowchart LR
  D[dev: inventario-api 2.3.1 ok] --> A1[aprobación]
  A1 --> C[cert: 2.3.1 ok]
  C --> A2[aprobación]
  A2 --> P[prod: 2.3.1 ok]
```

![Dashboard de Kubernetes, datos de ejemplo](img/dashboard-kubernetes.png)

### 6.3 Mobile

Maqueta del frente mobile (`tienda-movil`, `strategy_deploy_mobile`), con adaptadores Android e iOS.

<!-- diagrama: dashboard-mobile -->
```mermaid
flowchart LR
  D[dev: tienda-movil 3.1.0 ok] --> A1[aprobación]
  A1 --> C[cert: 3.1.0 ok]
  C --> A2[aprobación]
  A2 --> P[prod: 3.1.0 ok]
```

![Dashboard de mobile, datos de ejemplo](img/dashboard-mobile.png)

### 6.4 Bases de datos

Maqueta del frente de bases de datos (`catalogo-db`, `strategy_deploy_database`), con adaptadores relacional, en memoria, no relacional, vectorial y de grafos.

<!-- diagrama: dashboard-bases -->
```mermaid
flowchart LR
  D[dev: catalogo-db 1.8.0 ok] --> A1[aprobación]
  A1 --> C[cert: 1.8.0 ok]
  C --> A2[aprobación]
  A2 --> P[prod: 1.8.0 ok]
```

![Dashboard de bases de datos, datos de ejemplo](img/dashboard-bases-de-datos.png)

## 7. Verificación: ¿cumple con GitOps?


GitOps no depende de un producto de reconciliación en particular. Depende de cumplir los principios. Con lo definido en este documento, cada principio y cada criterio de alcance tiene un mecanismo concreto en Ansible sobre AAP.

| Principio o criterio | ¿Cumple? | Cómo lo cumple este diseño |
| --- | --- | --- |
| Declarativo | ✅ Cumple | El estado deseado (versiones, variables, manifiestos, configuración y migraciones) vive como datos en Git. Las estrategias convergen a ese estado. |
| Versionado e inmutable | ✅ Cumple | GitHub Enterprise con `main` protegida; el historial no se reescribe. Los artefactos y las imágenes se referencian por sha256 o digest. |
| Extraído y aplicado automáticamente desde Git | ✅ Cumple | El merge del PR dispara el webhook; Event-Driven Ansible lanza el Workflow del ambiente; AAP sincroniza el proyecto y ejecuta el Job Template, sin pasos manuales (salvo las aprobaciones configuradas). |
| Reconciliado continuamente | ✅ Cumple | Un job programado por ambiente ejecuta las estrategias en modo check y diff. En dev reconcilia; en cert y prod alerta y pide aprobación. EDA también reacciona a eventos del entorno. |
| Git es la única fuente de verdad | ✅ Cumple | GitHub Enterprise guarda el estado deseado. Consul se alimenta desde Git. Vault guarda los secretos, y en Git solo queda la referencia. |
| Sin cambios manuales en los entornos | ✅ Cumple | Los cambios llegan solo por pull request, con revisión y checks. AAP aplica únicamente lo que está en `main`. Nadie edita a mano el destino ni Consul como si fueran la fuente. |
| Rollback por `git revert` | ✅ Cumple | Un revert por PR dispara el mismo flujo y el ambiente converge a la versión anterior. Si un job falla, `rescue` vuelve de inmediato a la versión previa. |
| Auditoría | ✅ Cumple | Historial de Git, revisiones de PR, auditoría de jobs en AAP, `deploy_record` y las trazas de despliegue en el Collector. |
| Secretos fuera de Git | ✅ Cumple | El rol `secrets_ops` los obtiene de HashiCorp Vault. Los archivos de configuración en Git no llevan credenciales. |
| Configuración dinámica desde Git | ✅ Cumple | El rol `config_ops` publica en HashiCorp Consul el clave-valor que está en Git, revisado por PR. |
