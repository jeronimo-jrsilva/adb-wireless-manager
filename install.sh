#!/bin/bash
# ==============================================================================
# Instalador - ADB Wireless Manager
# ==============================================================================

BIN_DEST="$HOME/.local/bin"
APP_DEST="$HOME/.local/share/applications"
SRC_BIN="conectar-dispositivo"
SRC_DESKTOP="conectar-dispositivo.desktop"

echo "=== Instalando ADB Wireless Manager ==="

# 1. Garante caminhos de destino
mkdir -p "$BIN_DEST"
mkdir -p "$APP_DEST"

# 2. Copia os binários e define permissão
echo "Instalando script em $BIN_DEST..."
cp "$SRC_BIN" "$BIN_DEST/$SRC_BIN"
chmod +x "$BIN_DEST/$SRC_BIN"

# 3. Copia a entrada de desktop
echo "Instalando atalho de aplicativo em $APP_DEST..."
cp "$SRC_DESKTOP" "$APP_DEST/$SRC_DESKTOP"

# 4. Atualiza o banco do menu do sistema
if command -v update-desktop-database &>/dev/null; then
    update-desktop-database "$APP_DEST"
fi

# 5. Remove legados para evitar conflitos
echo "Limpando scripts e atalhos redundantes..."
rm -f "$BIN_DEST/conectar-moto"
rm -f "$APP_DEST/conectar-taablet.desktop"
rm -f "$APP_DEST/conectar-moto.desktop"

echo "Instalação concluída com sucesso!"
echo "Agora você pode abrir o Wofi e buscar por 'Conectar Dispositivo ADB'."
