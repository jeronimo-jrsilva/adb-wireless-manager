# 📱 ADB Wireless Manager v2 (Web UI + QR Code + scrcpy 5.1)

Gerenciador local em **Python (stdlib) + HTML/CSS/JS** para conectar dispositivos Android via **ADB Wireless** e abrir o **scrcpy 5.1** com perfis salvos por dispositivo, pareamento automático por **QR Code** e guia visual de pareamento por código.

## 🚀 Funcionalidades
- **Interface Web dedicada** (`http://127.0.0.1:18770`), lançada pelo Wofi (`Conectar Dispositivo ADB`) em modo WebApp (`brave --app=...`).
- **Pareamento por QR Code (Zero digitação):** gera QR nativo `WIFI:T:ADB;S:...;P:...;;` via `qrencode` e escuta o mDNS (`_adb-tls-pairing._tcp`) automaticamente para executar `adb pair`.
- **Pareamento guiado por código (6 dígitos):** instruções permanentes na tela + botão de auto-detecção da porta de pareamento na rede.
- **Radar mDNS unificado:** cruza dispositivos salvos com `_adb-tls-connect._tcp` sem duplicação, com fallback opcional via `nmap`.
- **Perfis `scrcpy 5.1` por dispositivo:** Espelhar (`--turn-screen-off`, `--stay-awake`, `--keyboard=uhid` pt-BR), Display Virtual (`--new-display`), Modo Câmera/OBS (`--video-source=camera --v4l2-sink=/dev/video10`) e Só Áudio (`--no-video`).
- **Multi-sessão real:** abra Tablet e Celular simultaneamente e gerencie cada janela ou conexão ADB no painel.
- **Console de Diagnóstico:** histórico colapsável dos comandos executados.

## 🛠️ Instalação
```bash
./install.sh
```

## 🔧 Comandos auxiliares
- `conectar-dispositivo` — Sobe o servidor (se necessário) e abre o Web App.
- `conectar-dispositivo --status` — Verifica se o servidor está online.
- `conectar-dispositivo --stop` — Encerra o servidor em segundo plano.
- `conectar-dispositivo --wofi` — Abre a versão legada em Wofi.

## 📚 Material de Estudo Associado
Guia completo de Engenharia Web construído a partir deste projeto:
`02_Cérebro/📖 Estudos/🧠 Guia_Completo_Engenharia_Web_ADB_Manager.md` (Vault MultiPurpose).
