#!/usr/bin/env bash
# Moldura em Lote - macOS / Linux
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Instale o Python 3 (python3) e tente de novo."; exit 1; }
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv || { echo "Falhou ao criar o ambiente. No Ubuntu/Debian: sudo apt install python3-venv python3-tk"; exit 1; }
fi
if [ ! -f .venv/pronto.txt ]; then
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install pillow numpy imageio-ffmpeg || exit 1
  .venv/bin/python -m pip install -c requirements.txt faster-whisper || echo "AVISO: nao consegui instalar a legenda automatica; o programa funciona sem ela."
  echo ok > .venv/pronto.txt
fi
exec .venv/bin/python moldura_videos.py "$@"
