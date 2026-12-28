#!/usr/bin/env bash
# ==============================================================================
# Instalador — ADB Wireless Manager v2.1 (Web UI + Launcher Linux)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DEST="$HOME/.local/bin"
APP_DEST="$HOME/.local/share/applications"

echo "=== Instalando ADB Wireless Manager v2.1 ==="

mkdir -p "$BIN_DEST" "$APP_DEST"

chmod +x "$SCRIPT_DIR/server.py"
chmod +x "$SCRIPT_DIR/conectar-dispositivo"

echo "Criando link do launcher em $BIN_DEST/conectar-dispositivo..."
ln -sf "$SCRIPT_DIR/conectar-dispositivo" "$BIN_DEST/conectar-dispositivo"

echo "Instalando atalho de aplicativo em $APP_DEST/conectar-dispositivo.desktop..."
sed "s|^Exec=.*|Exec=$BIN_DEST/conectar-dispositivo|" \
    "$SCRIPT_DIR/conectar-dispositivo.desktop" > "$APP_DEST/conectar-dispositivo.desktop"

if command -v update-desktop-database &>/dev/null; then
    update-desktop-database "$APP_DEST" || true
fi

echo "Instalação concluída!"
echo "Execute 'conectar-dispositivo' ou abra 'Conectar Dispositivo ADB' no seu launcher."
