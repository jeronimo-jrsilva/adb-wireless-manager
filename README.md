# 📱 ADB Wireless Manager

**Interface web local para parear, conectar e gerenciar dispositivos Android no Linux via QR Code, radar mDNS e perfis `scrcpy` — sem depender de cabo USB.**

<p align="left">
  <img src="https://img.shields.io/badge/Status-v2.1%20Est%C3%A1vel-22c55e?style=flat-square" alt="Status"/>
  <img src="https://img.shields.io/badge/Stack-Python%20stdlib%20%2B%20Web%20UI-ff5c1a?style=flat-square" alt="Stack"/>
  <img src="https://img.shields.io/badge/OS-Linux%20(Wayland%20%2F%20X11)-1b1e24?style=flat-square" alt="Linux"/>
  <a href="https://github.com/jeronimo-jrsilva"><img src="https://img.shields.io/badge/Jero%20Labs-@jero.labs-121316?style=flat-square&logo=github&logoColor=white" alt="Jero Labs"/></a>
  <img src="https://img.shields.io/badge/License-MIT-2c313b?style=flat-square" alt="License MIT"/>
</p>

---

## 🎯 Problema & Solução

Conectar celular ou tablet Android via **Depuração por Wi-Fi (`adb wireless`)** no Linux costuma exigir digitar IP, porta aleatória e código de pareamento no terminal toda vez que o roteador renova o DHCP.

O **ADB Wireless Manager** substitui esse atrito por um **Web App local leve (zero dependências Python externas)** com pareamento instantâneo por **QR Code**, detecção automática de porta via **mDNS (`avahi-browse`)**, fluxo **Anti-DHCP** em 1 clique, barra de ações ADB e perfis salvos do **`scrcpy`**.

---

## 🏗️ Arquitetura

```mermaid
flowchart LR
    Android["📱 Android\n(Depuração Wi-Fi)"] <-->|mDNS _adb-tls-*| Radar["📡 Radar mDNS / nmap\n(server.py · stdlib)"]
    Android -->|Escaneia QR Code| QR["🔳 Gerador QR\n(qrencode + Watcher)"]
    QR -->|adb pair automático| ADB["🔌 ADB Daemon"]
    Radar --> API["⚙️ HTTP API Local\n(127.0.0.1:18770)"]
    API <--> UI["🖥️ Web App Craft Dark\n(Obsidian & Creme)"]
    API -->|Perfis salvos| Scrcpy["🎬 scrcpy\n(Espelhar · Display Virtual · Câmera · Áudio)"]
    API -->|Ações rápidas| Tools["🛠️ Print · Acordar · MediaStore · APK"]
```

---

## ✨ Funcionalidades Principais (v2.1)

- **Pareamento por QR Code (zero digitação):** gera payload nativo `WIFI:T:ADB;S:...;P:...;;` via `qrencode` e escuta `_adb-tls-pairing._tcp` em tempo real para executar `adb pair` automaticamente.
- **Radar mDNS + Fluxo Anti-DHCP:** detecta dispositivos na LAN sem duplicação, ordena automaticamente (ativos → mais recentes) e permite atualizar IP/porta em 1 clique (`🔄 Atualizar IP`).
- **Perfis `scrcpy` por dispositivo (auto-save):** Espelhar (`--turn-screen-off`, `--stay-awake`, teclado `uhid` pt-BR), Display Virtual (`--new-display`), Modo Câmera/OBS (`v4l2-sink`), Só Áudio e opção *Não puxar áudio pro PC* com reconexão imediata.
- **Barra de Ações Rápidas ADB:** captura de tela direta para clipboard/pasta, acordar tela, rescan do MediaStore e **instalador de `.apk` via Wi-Fi (`adb install -r`)**.
- **Multi-sessão real & Card de Atalhos `scrcpy`:** gerencie celular e tablet simultaneamente no mesmo painel com tema alternável **Obsidian & Orange** / **Editorial Creme**.
- **Zero dependências Python:** backend 100% em `Python 3` (biblioteca padrão).

---

## 🚀 Instalação & Uso Rápido

### Pré-requisitos (Linux / Arch / CachyOS)
```bash
sudo pacman -S android-tools scrcpy avahi qrencode
# Opcional: nmap (fallback de varredura de rede) e wl-clipboard (Wayland)
```

### Instalação
```bash
git clone https://github.com/jeronimo-jrsilva/adb-wireless-manager.git
cd adb-wireless-manager
./install.sh
```

### Comandos
```bash
conectar-dispositivo          # Sobe o servidor local (127.0.0.1:18770) e abre o Web App
conectar-dispositivo --status # Verifica se o servidor está online
conectar-dispositivo --stop   # Encerra o servidor em segundo plano
```

---

## 📁 Estrutura do Projeto

```text
adb-wireless-manager/
├── server.py                     # Backend HTTP (Python stdlib), radar mDNS, QR watcher e controle scrcpy
├── web/                          # Interface Web Craft Dark (HTML/CSS/JS puro)
├── conectar-dispositivo          # Launcher CLI / modo WebApp
├── conectar-dispositivo.desktop  # Atalho de aplicativo Linux
├── install.sh                    # Instalador automático (~/.local/bin e ~/.local/share/applications)
├── LICENSE                       # Licença MIT
└── README.md
```

---

## 👤 Autor & Ecossistema

Construído por **Jeronimo Silva** no laboratório **Jero Labs** — automação, IA prática e ferramentas reais no Linux.

- 🌐 **Vitrine Pública:** [jeronimo-jrsilva.github.io/jerolabs](https://jeronimo-jrsilva.github.io/jerolabs/)
- 💼 **LinkedIn:** [linkedin.com/in/jeronimo-jrsilva](https://www.linkedin.com/in/jeronimo-jrsilva/)
- 📸 **Instagram:** [@jero.labs](https://instagram.com/jero.labs)
- 💻 **GitHub:** [github.com/jeronimo-jrsilva](https://github.com/jeronimo-jrsilva)
