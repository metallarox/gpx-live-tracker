#!/bin/bash
# GPX Live Tracker - creato da Elia Parussini
cd "$(dirname "$(readlink -f "$0")")"
if ! python3 -c "import tkinter, serial, qrcode" 2>/dev/null; then
  echo "Installo i pacchetti necessari (python3-tk, python3-serial)..."
  sudo apt install -y python3-tk python3-serial python3-qrcode
fi
if [ "$1" = "--cli" ]; then shift; exec python3 server.py --gpx "Prova_Codroipo_Villa_Manin.gpx" "$@"; fi
exec python3 gui.py
