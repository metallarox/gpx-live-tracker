#!/bin/bash
# Aggiunge "GPX Live Tracker" al menu delle applicazioni (Linux)
DIR="$(cd "$(dirname "$0")" && pwd)"
mkdir -p ~/.local/share/applications
cat > ~/.local/share/applications/gpx-live-tracker.desktop <<EOD
[Desktop Entry]
Type=Application
Name=GPX Live Tracker
Comment=Live tracking della corsa - creato da Elia Parussini
Exec=bash "$DIR/avvia.sh"
Path=$DIR
Icon=applications-science
Terminal=false
Categories=Utility;
EOD
echo "Fatto: cerca 'GPX Live Tracker' nel menu delle applicazioni."
