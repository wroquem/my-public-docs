# Diagramas: strategy_deploy_k8s

La [página interactiva de implementación](../estrategia-deploy-k8s.html) reúne las láminas de la v2 y se abre sin internet, con zoom, arrastre y pantalla completa.

La estrategia única `strategy_deploy_k8s` encadena roles atómicos. Recibe `k8s_manifests`, una lista de archivos o la URL de un paquete descargado con `file_ops.download`, y valida el `kind` de cada manifiesto antes de aplicarlo. Admite Secret, ConfigMap, Service, Deployment, StatefulSet y Route; si falta el kind o no está permitido, falla antes de modificar el clúster.

La estrategia aplica primero Secret y ConfigMap, luego Service, después Deployment o StatefulSet y al final Route. Ante un fallo, la recuperación recorre el orden inverso. `image_tag` permite indicar la versión de imagen; `k8s_restart_after_config` controla el reinicio cuando solo cambia la configuración.

Los escenarios contemplan cambios solo de Deployment, solo de ConfigMap y de ambos. Si cambia el Deployment, su rollout ocurre al aplicarlo; si solo cambia ConfigMap, puede reiniciarse el Deployment para recoger la configuración.

## Archivos

| Lámina | SVG | Fuente Mermaid |
|---|---|---|
| Capas | [01-capas.svg](01-capas.svg) | [01-capas.mmd](01-capas.mmd) |
| Flujo de variables | [02-flujo-variables.svg](02-flujo-variables.svg) | [02-flujo-variables.mmd](02-flujo-variables.mmd) |
| Estrategia | [03-estrategia.svg](03-estrategia.svg) | — |
| Escenarios | [04-escenarios.svg](04-escenarios.svg) | — |
| Ejemplo A: solo ConfigMap | [05-ejemplo-a-solo-configmap.svg](05-ejemplo-a-solo-configmap.svg) | [05-ejemplo-a-solo-configmap.mmd](05-ejemplo-a-solo-configmap.mmd) |
| Ejemplo B: Deployment y ConfigMap | [06-ejemplo-b-deployment-y-configmap.svg](06-ejemplo-b-deployment-y-configmap.svg) | [06-ejemplo-b-deployment-y-configmap.mmd](06-ejemplo-b-deployment-y-configmap.mmd) |
