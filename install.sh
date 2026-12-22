#!/bin/bash
# ==============================================================================
# Instalador — ADB Wireless Manager v2 (Web UI + Launcher Wofi)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DEST="$HOME/.local/bin"
APP_DEST="$HOME/.local/share/applications"

echo "=== Instalando ADB Wireless Manager v2 ==="

mkdir -p "$BIN_DEST" "$APP_DEST"

chmod +x "$SCRIPT_DIR/server.py"
chmod +x "$SCRIPT_DIR/conectar-dispositivo"
[ -f "$SCRIPT_DIR/conectar-dispositivo-wofi.bak" ] && chmod +x "$SCRIPT_DIR/conectar-dispositivo-wofi.bak"

echo "Instalando launcher em $BIN_DEST/conectar-dispositivo..."
cp "$SCRIPT_DIR/conectar-dispositivo" "$BIN_DEST/conectar-dispositivo"
chmod +x "$BIN_DEST/conectar-dispositivo"

if [ -f "$SCRIPT_DIR/conectar-dispositivo-wofi.bak" ]; then
    cp "$SCRIPT_DIR/conectar-dispositivo-wofi.bak" "$BIN_DEST/conectar-dispositivo-wofi.bak"
    chmod +x "$BIN_DEST/conectar-dispositivo-wofi.bak"
fi

echo "Instalando atalho de aplicativo em $APP_DEST/conectar-dispositivo.desktop..."
cp "$SCRIPT_DIR/conectar-dispositivo.desktop" "$APP_DEST/conectar-dispositivo.desktop"

if command -v update-desktop-database &>/dev/null; then
    update-desktop-database "$APP_DEST" || true
fi

echo "Limpando legados antigos..."
rm -f "$BIN_DEST/conectar-moto"
rm -f "$APP_DEST/conectar-taablet.desktop"
rm -f "$APP_DEST/conectar-moto.desktop"

echo "Instalação concluída!"
echo "Abra o Wofi e procure por 'Conectar Dispositivo ADB' (ou rode: conectar-dispositivo)."
