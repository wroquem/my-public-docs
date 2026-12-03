# My Public Docs

Abre el [índice](index.html) en el navegador. La documentación funciona sin internet.

- [Diseño del despliegue](docs/diseno-despliegue-openshift.html) y [fuente Markdown](docs/diseno-despliegue-openshift.md)
- [Implementación v2 interactiva](docs/estrategia-deploy-k8s.html): se abre en local y permite usar zoom, arrastre y pantalla completa.
- [Definiciones](docs/diagramas/definiciones.md) y [carpeta de diagramas](docs/diagramas/)
- [Plantilla de inventario](docs/inventario-plantilla.xlsx)

`python3 tools/build-html.py` regenera el índice y el HTML del diseño; no sobrescribe la página interactiva, que se mantiene a mano. Se requieren Python 3 con `markdown`, mermaid-cli (`mmdc`) y Chrome o Chromium en el PATH. Los SVG usan fuentes del sistema.
