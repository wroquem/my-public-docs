# Guía completa de GitOps: fundamentos e implementación, parte 1

Este documento presenta el marco conceptual de GitOps según el estándar OpenGitOps de la Cloud Native Computing Foundation (CNCF): qué es GitOps, los cuatro principios normativos, los pilares arquitectónicos, las fronteras de lo que es y lo que no es, y la matriz de componentes genéricos y herramientas. Es un texto genérico, sin secretos ni datos de un entorno concreto.

## Qué es GitOps

Según el estándar formal definido por OpenGitOps (proyecto de la CNCF respaldado por AWS, GitHub, Microsoft, Red Hat y Weaveworks), GitOps no es una herramienta específica ni un simple pipeline de CI/CD, sino un modelo operativo de ingeniería de sistemas.

Su tesis central consiste en trasladar la disciplina del desarrollo de software (control de versiones, revisión por pares, pruebas automatizadas y trazabilidad criptográfica) a la operación completa de infraestructura y aplicaciones, convirtiendo a un repositorio versionado en la única fuente de verdad (*Single Source of Truth*) y delegando la ejecución a un sistema de control en bucle cerrado.

## Los 4 principios normativos de OpenGitOps

El estándar establece cuatro axiomas obligatorios. Si falta alguno, el flujo corresponde a automatización tradicional o a infraestructura como código (IaC), pero no a GitOps.

| # | Principio oficial | Definición técnica | Impacto operativo |
| --- | --- | --- | --- |
| 1 | Declarativo (*Declarative*) | El estado deseado del sistema se expresa como datos estructurados (YAML, JSON, HCL) que describen el resultado final, no como scripts imperativos con pasos secuenciales (`if/else`, comandos). | Elimina la ambigüedad: el sistema sabe qué debe existir (por ejemplo, 3 réplicas, versión `v2.4.1`, políticas de red), sin importar el estado previo. |
| 2 | Versionado e inmutable (*Versioned and Immutable*) | El estado deseado se almacena en un sistema con historial inmutable y versionado (Git u OCI Registries), donde cada cambio es un objeto rastreable y reversible. | Garantiza auditoría completa (quién, cuándo y por qué cambió algo) y permite rollbacks deterministas mediante `git revert`. |
| 3 | Extraído automáticamente (*Pulled Automatically*) | Agentes de software (controladores u operadores) dentro del entorno destino extraen (*pull*) las declaraciones desde la fuente de verdad, sin intervención humana ni disparos externos (*push*). | Aísla la red de producción: el entorno destino nunca expone credenciales de escritura hacia servidores externos de CI. |
| 4 | Reconciliado continuamente (*Continuously Reconciled*) | Los agentes observan constantemente el estado real y lo comparan contra el estado deseado, ejecutando acciones correctivas automáticas ante cualquier divergencia. | Provee auto-reparación (*self-healing*) permanente frente a fallos de nodos o cambios manuales no autorizados (*configuration drift*). |

## Pilares arquitectónicos

1. **Bucle de reconciliación cerrado** (*Closed-Loop Control Theory*). GitOps sustituye los despliegues puntuales por un ciclo infinito de convergencia: Observar, calcular la diferencia (*Diff*) y converger (*Act*) hasta que el estado real coincida con el estado deseado.

```mermaid
flowchart LR
  O[Observar] --> D[Calcular diferencia]
  D --> A[Converger]
  A --> O
```

El ciclo se repite hasta que el estado real es equivalente al estado deseado.

2. **Frontera estricta entre CI y CD.**
   - **Integración continua (CI):** compila código, ejecuta pruebas, construye un artefacto inmutable y termina modificando una referencia declarativa en el repositorio GitOps (mediante un commit o un pull request).
   - **Entrega continua (CD):** comienza cuando el operador GitOps detecta el cambio en Git y lo materializa en el entorno. El pipeline de CI nunca ejecuta comandos directos sobre producción.

3. **Seguridad zero-trust y gobernanza por código.** Al invertir el flujo hacia un modelo *pull*, no se exponen credenciales administrativas de producción en herramientas externas de CI. Todo cambio exige un pull request aprobado y validaciones de políticas (*Policy-as-Code*).

## Fronteras: qué es y qué no es GitOps

| Dimensión | Esto no es GitOps (antipatrones / *push* CI/CD) | Esto sí es GitOps (estándar OpenGitOps) |
| --- | --- | --- |
| Mecanismo de entrega | Un pipeline ejecuta `kubectl apply` o `terraform apply` al hacer *push* a una rama. | Un controlador dentro del entorno detecta el commit en Git y sincroniza el estado. |
| Detección de cambios manuales | Si alguien edita algo en producción por consola, nadie se entera hasta el próximo despliegue. | El reconciliador detecta la deriva en segundos y revierte el cambio manual automáticamente. |
| Causa del despliegue | Imperativa y puntual (disparada por un job que puede fallar a mitad de camino). | Declarativa y continua (el sistema insiste hasta converger al estado exacto de Git). |
| Fuente de la verdad | Dispersa entre el estado vivo del servidor, las variables del CI y los scripts. | Única y centralizada en el historial inmutable del repositorio Git. |

## Matriz de componentes genéricos y herramientas

| Componente genérico | Responsabilidad arquitectónica | Microservicios (Kubernetes / OpenShift) | Aplicaciones móviles (iOS / Android) | Despliegues tradicionales (máquinas virtuales / bare metal) |
| --- | --- | --- | --- | --- |
| 1. Repositorio de código | Aloja el código fuente y dispara los eventos de integración. | GitHub (un repositorio por microservicio) | GitHub (repositorio nativo o multiplataforma) | GitHub (repositorio del monolito o servicio) |
| 2. Pipeline de CI | Compila, prueba, genera artefactos inmutables y actualiza el repositorio GitOps. | GitHub Actions (imagen OCI con etiqueta SHA) | GitHub Actions (binarios `.aab` e `.ipa`) | GitHub Actions (paquetes `.jar`, `.deb` o imágenes AMI) |
| 3. Almacén de artefactos | Custodia los binarios o imágenes versionadas. | GHCR / Quay / Docker Registry | TestFlight / Google Play Internal Track | Nexus / Artifactory / S3 / imágenes de Packer |
| 4. Repositorio de configuración (GitOps) | Almacena la definición declarativa por ambiente (`dev`, `staging`, `prod`). | GitHub (YAML, Helm Charts, Kustomize) | GitHub (`release-manifest.yaml` y *flags* en JSON) | GitHub (archivos `.tf` de Terraform y playbooks de Ansible) |
| 5. Adaptador GitOps | Observa Git y reconcilia el estado real con el deseado. | Argo CD (OpenShift GitOps) o Flux CD | Fastlane (tiendas) y sincronización hacia Firebase / LaunchDarkly | Terraform (infraestructura y máquinas virtuales) y Ansible (`ansible-pull` / AWX) |
| 6. Destino de despliegue | Entorno final donde opera la carga de trabajo. | Red Hat OpenShift / Kubernetes | App Store / Google Play y dispositivos finales | Máquinas virtuales (nube o en sitio) |
