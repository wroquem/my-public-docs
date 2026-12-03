#!/usr/bin/env python3
"""Genera la documentación HTML autocontenida desde la raíz del repositorio."""
import html
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

if len(sys.argv) > 1:
    print('uso: python3 tools/build-html.py', file=sys.stderr)
    raise SystemExit(0 if sys.argv[1:] in (['--help'], ['-h']) else 2)

import markdown

ROOT = Path(__file__).resolve().parent.parent
FONT = 'system-ui, "Segoe UI", Tahoma, Geneva, Verdana, Arial, sans-serif'
CSS = '''
* { box-sizing: border-box; }
body { margin: 0; color: #222; background: #fff; font: 16px/1.6 system-ui, "Segoe UI", Tahoma, Geneva, Verdana, Arial, sans-serif; }
header { background: #f1f3f5; border-bottom: 1px solid #d2d6da; }
header nav, main { max-width: 1100px; margin: auto; padding: 1rem 1.5rem; }
nav a { margin-right: 1.5rem; }
a { color: #064f9b; }
h1, h2, h3 { line-height: 1.25; margin-top: 1.7em; }
h1 { margin-top: .5em; }
table { border-collapse: collapse; display: block; overflow-x: auto; max-width: 100%; }
th, td { border: 1px solid #aab1b8; padding: .5rem .7rem; text-align: left; vertical-align: top; }
th { background: #f1f3f5; }
pre, code { background: #f1f3f5; border-radius: 3px; }
code { padding: .1em .25em; }
pre { padding: 1rem; overflow-x: auto; }
pre code { padding: 0; }
.diagram { max-width: 1600px; margin: 1.5rem auto; }
.diagram svg { width: 100%; height: auto; }
'''


def page(title, nav, body):
    return f'''<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>{CSS}</style>
</head>
<body>
<header><nav>{nav}</nav></header>
<main>
{body}
</main>
</body>
</html>
'''


def render_diagrams(text):
    pattern = re.compile(r'^```mermaid[ \t]*\n(.*?)^```[ \t]*$', re.MULTILINE | re.DOTALL)
    diagrams = []
    with tempfile.TemporaryDirectory() as tmp:
        temp = Path(tmp)
        browser = next((shutil.which(name) for name in ('google-chrome-stable', 'google-chrome', 'chromium') if shutil.which(name)), None)
        if not browser:
            raise SystemExit('No se encontró google-chrome-stable, google-chrome ni chromium.')
        config = temp / 'puppeteer.json'
        config.write_text(json.dumps({'executablePath': browser, 'args': ['--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage']}), encoding='utf-8')

        def render(match):
            number = len(diagrams)
            source = temp / f'diagram-{number}.mmd'
            output = temp / f'diagram-{number}.svg'
            source.write_text(match.group(1), encoding='utf-8')
            subprocess.run(['mmdc', '-i', str(source), '-o', str(output), '-t', 'neutral', '-b', 'white', '-w', '1600', '-p', str(config)], check=True)
            svg = output.read_text(encoding='utf-8')
            # Mermaid genera declaraciones CSS y atributos SVG para las fuentes.
            svg = re.sub(r'font-family\s*:\s*[^;}]+', lambda m: 'font-family:' + FONT, svg)
            svg = re.sub(r'font-family="[^"]*"', 'font-family="system-ui, Segoe UI, Tahoma, Geneva, Verdana, Arial, sans-serif"', svg)
            diagrams.append(svg)
            return f'\n\nMERMAIDDIAGRAMPLACEHOLDER{number}END\n\n'

        text = pattern.sub(render, text)
    return text, diagrams


def render_page(source_path, output_path, nav):
    source = source_path.read_text(encoding='utf-8')
    heading = re.search(r'^#\s+(.+?)\s*$', source, re.MULTILINE)
    if not heading:
        raise SystemExit(f'El documento {source_path} no contiene un título H1.')
    text, diagrams = render_diagrams(source)
    body = markdown.markdown(text, extensions=['tables', 'fenced_code', 'sane_lists'])
    for number, svg in enumerate(diagrams):
        placeholder = f'<p>MERMAIDDIAGRAMPLACEHOLDER{number}END</p>'
        if placeholder not in body:
            raise ValueError(f'No se encontró el marcador del diagrama en {source_path}.')
        body = body.replace(placeholder, '<div class="diagram">' + svg + '</div>', 1)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(page(heading.group(1), nav, body), encoding='utf-8')


def main():
    render_page(
        ROOT / 'docs/diseno-despliegue-openshift.md',
        ROOT / 'docs/diseno-despliegue-openshift.html',
        '<a href="../index.html">Índice</a><a href="estrategia-deploy-k8s.html">Diagramas de la estrategia</a><a href="gitops/guia-completa-gitops-parte-1.html">GitOps</a><a href="inventario-plantilla.xlsx">Plantilla de inventario</a>',
    )
    render_page(
        ROOT / 'docs/gitops/guia-completa-gitops-parte-1.md',
        ROOT / 'docs/gitops/guia-completa-gitops-parte-1.html',
        '<a href="../../index.html">Índice</a><a href="../diseno-despliegue-openshift.html">Diseño del despliegue</a><a href="guia-completa-gitops-parte-1.md">Fuente Markdown</a>',
    )
    index_body = (
        '<h1>My Public Docs</h1>\n'
        '<p>Documentación pública de diseño, con ejemplos ficticios y sin secretos. Se abre localmente haciendo doble clic en este archivo.</p>\n'
        '<ul>\n'
        '<li><a href="docs/diseno-despliegue-openshift.html">Diseño del flujo de despliegue en OpenShift</a></li>\n'
        '<li><a href="docs/estrategia-deploy-k8s.html">Implementación interactiva de la estrategia</a></li>\n'
        '<li><a href="docs/gitops/guia-completa-gitops-parte-1.html">GitOps: fundamentos, parte 1</a> (<a href="docs/gitops/guia-completa-gitops-parte-1.md">Markdown</a>)</li>\n'
        '<li><a href="docs/inventario-plantilla.xlsx">Plantilla de inventario</a></li>\n'
        '</ul>'
    )
    (ROOT / 'index.html').write_text(page('My Public Docs', '<a href="index.html">Inicio</a>', index_body), encoding='utf-8')


if __name__ == '__main__':
    main()
