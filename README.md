# My Public Docs

Para consultar la documentación, clona o descarga el repositorio como ZIP y abre [index.html](index.html) con doble clic en el navegador. No hace falta un servidor.

- [Fuente Markdown](docs/diseno-despliegue-openshift.md)
- [Documento HTML](docs/diseno-despliegue-openshift.html)
- [Plantilla de inventario](docs/inventario-plantilla.xlsx)

Para regenerar los archivos HTML, ejecuta `python3 tools/build-html.py`. Se requiere Python 3 con el paquete `markdown`, mermaid-cli (`mmdc`) y Chrome o Chromium en el PATH (`google-chrome-stable`, `google-chrome` o `chromium`) para el diagrama.
