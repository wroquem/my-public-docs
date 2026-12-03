#!/usr/bin/env bash
# Empaqueta una carpeta de manifiestos en un tar.gz reproducible e imprime su SHA-256.
# Es lo que hace la herramienta de release antes de publicar el paquete en el repositorio de
# artefactos: el mismo contenido siempre produce el mismo SHA-256.
# Uso: ./empaquetar.sh ejemplo-1-despliegue-completo/paquete salida/manifests.tar.gz
set -euo pipefail
origen="${1:?uso: $0 <carpeta-de-manifiestos> <salida.tar.gz>}"
salida="${2:?uso: $0 <carpeta-de-manifiestos> <salida.tar.gz>}"
mkdir -p "$(dirname "$salida")"
tar --sort=name --mtime='UTC 2020-01-01' --owner=0 --group=0 --numeric-owner \
  -C "$origen" -cf - . | gzip -n > "$salida"
sha256sum "$salida"
