# 📱 ADB Wireless Manager & scrcpy Launcher

Ferramenta leve e dinâmica em Shell Script para gerenciar conexões **ADB Wireless** e iniciar o **scrcpy** de forma concorrente em sistemas Linux/Wayland (otimizada para o compositor **Niri** e launcher **Wofi**).

---

## 🚀 Funcionalidades

- **Menu Principal Dinâmico (Wofi):** Lista dispositivos salvos de forma interativa.
- **Pareamento Automatizado (ADB Pair):** Abre caixas de diálogo gráficas nativas no Wayland para entrada de código e porta de pareamento.
- **Autodetecção de Portas (nmap):** Varre o dispositivo e localiza a porta dinâmica ativa para conexão rápida.
- **Gerenciamento no Menu (GUI):** Opções gráficas para `+ Adicionar Novo Dispositivo` e `- Remover Dispositivo` sem precisar tocar no código.
- **Sem Dados Privados no Repositório:** A lista de dispositivos e IPs fica armazenada localmente em `~/.config/adb-wireless-manager/devices.conf`, garantindo que você possa compartilhar este repositório no GitHub sem expor sua rede pessoal!
- **Instâncias Concorrentes:** Suporta abrir telas de múltiplos dispositivos ao mesmo tempo.

---

## 🛠️ Dependências

Certifique-se de que os pacotes abaixo estão instalados no seu sistema:

```bash
# No Arch Linux/CachyOS:
sudo pacman -S android-tools nmap wofi scrcpy libnotify
```

---

## 📦 Instalação

1. Clone o repositório em uma pasta local.
2. Dê permissão de execução e rode o script de instalação:

```bash
chmod +x install.sh
./install.sh
```

O instalador:
1. Copia o script para `~/.local/bin/conectar-dispositivo`.
2. Cria o atalho de aplicativo em `~/.local/share/applications/conectar-dispositivo.desktop` (permitindo abrir via Wofi pesquisando por "Conectar Dispositivo ADB").
3. Limpa atalhos antigos obsoletos (`conectar-moto`, `conectar-taablet.desktop`, etc.).

---

## ⚙️ Configuração Local

Os dados dos seus dispositivos são salvos no arquivo de texto simples:
`~/.config/adb-wireless-manager/devices.conf`

Formato:
```text
Nome_Dispositivo|Endereço_IP
```

*Nota: Você pode gerenciar esse arquivo manualmente ou usar as opções dinâmicas diretamente no menu do Wofi!*
