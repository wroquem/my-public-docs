# My Public Docs

Clona el repositorio o descarga el ZIP, descomprímelo y abre [index.html](index.html) con doble clic en el navegador. La documentación funciona sin internet.

- [Diseño en HTML](docs/diseno-despliegue-openshift.html) y [fuente Markdown](docs/diseno-despliegue-openshift.md)
- [Diagramas en HTML](docs/estrategia-deploy-k8s.html), [definiciones](docs/diagramas/definiciones.md) y [archivos de diagramas](docs/diagramas/)
- [Plantilla de inventario](docs/inventario-plantilla.xlsx)

Para regenerar todos los HTML, ejecuta `python3 tools/build-html.py`. Se requiere Python 3 con `markdown`, mermaid-cli (`mmdc`) y Chrome o Chromium en el PATH (`google-chrome-stable`, `google-chrome` o `chromium`).

Los SVG usan fuentes del sistema (no se distribuyen tipografías); las PNG ya tienen el dibujo rasterizado.
