#!/usr/bin/env bash
# Instalación NVN en macOS / Linux (mismo resultado que instalar.ps1).
# Uso:  bash scripts/instalar.sh pc-casa [~/NVN/datos]
set -euo pipefail
EQUIPO="${1:?Indica el nombre del equipo, ej. laptop}"
DATOS="${2:-$HOME/NVN/datos}"
cd "$(dirname "$0")/.."

for b in python3 ffmpeg ffprobe node git; do
  command -v "$b" >/dev/null || { echo "Falta $b (macOS: brew install python@3.12 ffmpeg node git)"; exit 1; }
done
python3 -c 'import sys; assert sys.version_info >= (3, 11), "Se requiere Python 3.11+"'

[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip install --no-deps -e .

mkdir -p "$HOME/.nvn" "$DATOS"
if [ ! -f "$HOME/.nvn/config.toml" ]; then
  sed -e "s|^nombre = \"\"|nombre = \"$EQUIPO\"|" -e "s|^datos_dir = \"\"|datos_dir = \"$DATOS\"|" \
    config/ejemplo.toml > "$HOME/.nvn/config.toml"
  echo "Creado ~/.nvn/config.toml"
fi
[ -f "$HOME/.nvn/secretos.toml" ] || { cp config/secretos.ejemplo.toml "$HOME/.nvn/secretos.toml"; chmod 600 "$HOME/.nvn/secretos.toml"; echo "Creado ~/.nvn/secretos.toml (complétalo)"; }
echo "Listo. Ejecuta: .venv/bin/nvn verificar"
