#!/usr/bin/env python3
"""
ADB Wireless Manager v2 — Backend HTTP/REST Local (stdlib pura)
===============================================================
Serve a interface Web (web/) e expõe endpoints REST em 127.0.0.1:18770 para:
- Descoberta ao vivo via mDNS/Avahi (_adb-tls-connect._tcp e _adb-tls-pairing._tcp)
- Pareamento automático por QR Code (WIFI:T:ADB;S:...;P:...;;) via qrencode + watcher mDNS
- Pareamento guiado por código de 6 dígitos
- Lançamento multi-sessão do scrcpy 5.1 com perfis (espelhar, display virtual, webcam/OBS, áudio)
- Persistência atômica de dispositivos e preferências em ~/.config/adb-wireless-manager/devices.json
"""

from __future__ import annotations

import argparse
import collections
import json
import mimetypes
import os
import re
import secrets
import shutil
import signal
import subprocess
import threading
import time
import urllib.parse
import uuid
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Constantes e Caminhos
# ---------------------------------------------------------------------------

APP_DIR = Path(__file__).resolve().parent
WEB_DIR = APP_DIR / "web"
CONFIG_DIR = Path.home() / ".config" / "adb-wireless-manager"
DEVICES_JSON = CONFIG_DIR / "devices.json"
LEGACY_DEVICES_CONF = CONFIG_DIR / "devices.conf"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18770

DEFAULT_PROFILE: Dict[str, Any] = {
    "mode": "mirror",  # mirror | virtual_display | camera | audio_only
    "bitrate": "6M",
    "max_fps": 60,
    "max_size": 0,  # 0 = nativo
    "turn_screen_off": True,
    "stay_awake": True,
    "uhid_keyboard": True,
    "no_audio": False,
    "new_display_res": "1920x1080/240",
    "camera_facing": "back",  # back | front
    "v4l2_sink": "/dev/video10",
    "camera_preview": True,
    "video_codec": "h264",
}

IP_REGEX = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")


# ---------------------------------------------------------------------------
# Estado em Memória (Thread-Safe)
# ---------------------------------------------------------------------------

STATE_LOCK = threading.Lock()
ACTIVE_SESSIONS: Dict[str, Dict[str, Any]] = {}
SESSION_PROCS: Dict[str, subprocess.Popen] = {}
EVENT_LOGS: collections.deque = collections.deque(maxlen=250)
MDNS_CACHE_TTL = 90.0
MDNS_CACHE: Dict[Tuple[str, int], Dict[str, Any]] = {}

QR_LOCK = threading.Lock()
QR_SESSION: Dict[str, Any] = {
    "active": False,
    "status": "idle",  # idle | waiting | pairing | paired | error | expired | cancelled
    "session_id": None,
    "service_name": None,
    "password": None,
    "qr_svg": None,
    "started_at": 0.0,
    "expires_at": 0.0,
    "message": "",
    "paired_ip": None,
    "paired_port": None,
    "connect_port": None,
    "raw_output": "",
}
QR_STOP_EVENT: Optional[threading.Event] = None


# ---------------------------------------------------------------------------
# Utilitários de Log e Persistência
# ---------------------------------------------------------------------------


def add_log(level: str, message: str, detail: str = "") -> None:
    """Registra evento no buffer circular para o console da interface web."""
    entry = {
        "time": datetime.now().strftime("%H:%M:%S"),
        "level": level,  # info | ok | warn | err
        "message": message,
        "detail": detail.strip(),
    }
    with STATE_LOCK:
        EVENT_LOGS.appendleft(entry)


def _merge_profile(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    prof = dict(DEFAULT_PROFILE)
    if isinstance(raw, dict):
        for k in DEFAULT_PROFILE:
            if k in raw:
                prof[k] = raw[k]
    return prof


def _slug_id(name: str, ip: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "device"
    suffix = ip.split(".")[-1] if IP_REGEX.match(ip) else secrets.token_hex(2)
    return f"{base}-{suffix}"


def ensure_config() -> List[Dict[str, Any]]:
    """Carrega devices.json; se não existir, migra devices.conf legado."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if DEVICES_JSON.exists():
        try:
            data = json.loads(DEVICES_JSON.read_text(encoding="utf-8"))
            if isinstance(data, list):
                cleaned = []
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("name", "")).strip()
                    ip = str(item.get("ip", "")).strip()
                    if not name or not ip:
                        continue
                    cleaned.append(
                        {
                            "id": str(item.get("id") or _slug_id(name, ip)),
                            "name": name,
                            "ip": ip,
                            "icon": str(item.get("icon") or ("tablet" if "tablet" in name.lower() else "phone")),
                            "notes": str(item.get("notes") or ""),
                            "profile": _merge_profile(item.get("profile")),
                        }
                    )
                return cleaned
        except Exception as exc:
            add_log("err", "Falha ao ler devices.json; usando lista vazia.", str(exc))
            return []

    migrated: List[Dict[str, Any]] = []
    if LEGACY_DEVICES_CONF.exists():
        for line in LEGACY_DEVICES_CONF.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or "|" not in line:
                continue
            name, ip = [part.strip() for part in line.split("|", 1)]
            if name and ip:
                migrated.append(
                    {
                        "id": _slug_id(name, ip),
                        "name": name,
                        "ip": ip,
                        "icon": "tablet" if "tablet" in name.lower() else "phone",
                        "notes": "Migrado de devices.conf",
                        "profile": _merge_profile(
                            {"bitrate": "10M"} if "tablet" in name.lower() else None
                        ),
                    }
                )
    if not migrated:
        migrated = [
            {
                "id": "tablet-68",
                "name": "Tablet",
                "ip": "192.168.0.68",
                "icon": "tablet",
                "notes": "",
                "profile": _merge_profile({"bitrate": "10M"}),
            },
            {
                "id": "moto-g04s-71",
                "name": "Moto G04s",
                "ip": "192.168.0.71",
                "icon": "phone",
                "notes": "",
                "profile": _merge_profile(None),
            },
        ]

    save_devices(migrated)
    add_log("info", f"Configuração inicializada com {len(migrated)} dispositivo(s).")
    return migrated


def save_devices(devices: List[Dict[str, Any]]) -> None:
    """Gravação atômica em devices.json + sincronização de devices.conf para retrocompatibilidade."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp_json = DEVICES_JSON.with_suffix(".json.tmp")
    tmp_json.write_text(json.dumps(devices, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp_json, DEVICES_JSON)

    legacy_lines = [f"{d['name']}|{d['ip']}" for d in devices if d.get("name") and d.get("ip")]
    tmp_conf = LEGACY_DEVICES_CONF.with_suffix(".conf.tmp")
    tmp_conf.write_text("\n".join(legacy_lines) + ("\n" if legacy_lines else ""), encoding="utf-8")
    os.replace(tmp_conf, LEGACY_DEVICES_CONF)


# ---------------------------------------------------------------------------
# Camada de Sistema: ADB, Avahi/mDNS, Nmap, QR Code e scrcpy
# ---------------------------------------------------------------------------


def check_dependencies() -> Dict[str, bool]:
    tools = ["adb", "scrcpy", "avahi-browse", "qrencode", "nmap"]
    return {t: shutil.which(t) is not None for t in tools}


def run_cmd(cmd: List[str], timeout: float = 8.0, input_text: Optional[str] = None) -> Tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", f"Tempo limite excedido ({timeout}s) ao executar: {' '.join(cmd)}"
    except FileNotFoundError:
        return 127, "", f"Comando não encontrado: {cmd[0]}"
    except Exception as exc:
        return 1, "", str(exc)


def ensure_adb_server() -> None:
    run_cmd(["adb", "start-server"], timeout=5.0)


def parse_avahi_output(raw: str) -> List[Dict[str, Any]]:
    """
    Faz parsing do formato parsable (-p) do avahi-browse:
    =;iface;IPv4;service_name;_adb-tls-connect._tcp;local;host;192.168.0.71;41235;"txt=..."
    """
    results: List[Dict[str, Any]] = []
    seen = set()
    for line in raw.splitlines():
        if not line.startswith("="):
            continue
        parts = line.split(";")
        if len(parts) < 10:
            continue
        proto = parts[2]
        if proto != "IPv4":
            continue
        service_name = parts[3]
        service_type = parts[4]
        hostname = parts[6]
        ip = parts[7]
        port_str = parts[8]
        txt = parts[9]
        if not IP_REGEX.match(ip) or not port_str.isdigit():
            continue
        port = int(port_str)
        key = (ip, port, service_type)
        if key in seen:
            continue
        seen.add(key)

        friendly = ""
        m_name = re.search(r'name=([^"\s]+)', txt)
        if m_name:
            friendly = m_name.group(1)

        results.append(
            {
                "service_name": service_name,
                "service_type": service_type,
                "hostname": hostname,
                "friendly_name": friendly,
                "ip": ip,
                "port": port,
                "txt": txt,
            }
        )
    return results


def update_mdns_cache(services: List[Dict[str, Any]]) -> None:
    """Atualiza cache em memória de serviços mDNS vistos recentemente (evita piscar no ?fast=1)."""
    now = time.time()
    with STATE_LOCK:
        for svc in services:
            ip = svc.get("ip")
            port = svc.get("port")
            if ip and isinstance(port, int):
                MDNS_CACHE[(ip, port)] = {**svc, "_seen_at": now}
        expired = [k for k, v in MDNS_CACHE.items() if now - v.get("_seen_at", 0.0) > MDNS_CACHE_TTL]
        for k in expired:
            MDNS_CACHE.pop(k, None)


def get_cached_mdns() -> List[Dict[str, Any]]:
    """Retorna serviços _adb-tls-connect._tcp vistos dentro do TTL."""
    now = time.time()
    with STATE_LOCK:
        expired = [k for k, v in MDNS_CACHE.items() if now - v.get("_seen_at", 0.0) > MDNS_CACHE_TTL]
        for k in expired:
            MDNS_CACHE.pop(k, None)
        return [{k: v for k, v in entry.items() if k != "_seen_at"} for entry in MDNS_CACHE.values()]


def discover_mdns(service_type: str = "_adb-tls-connect._tcp", timeout: float = 1.6) -> List[Dict[str, Any]]:
    """Descobre serviços ADB via Avahi/mDNS na rede local."""
    if not shutil.which("avahi-browse"):
        return get_cached_mdns() if service_type == "_adb-tls-connect._tcp" else []
    _, out, _ = run_cmd(
        ["avahi-browse", "-t", service_type, "-r", "-p"],
        timeout=timeout,
    )
    parsed = parse_avahi_output(out)
    if service_type == "_adb-tls-connect._tcp":
        update_mdns_cache(parsed)
        return get_cached_mdns()
    return parsed


def list_adb_connected() -> List[Dict[str, str]]:
    """Retorna alvos atualmente conectados no daemon ADB."""
    _, out, _ = run_cmd(["adb", "devices", "-l"], timeout=4.0)
    devices: List[Dict[str, str]] = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        model = ""
        for token in parts[2:]:
            if token.startswith("model:"):
                model = token.split(":", 1)[1].replace("_", " ")
        ip = serial.split(":")[0] if ":" in serial else ""
        port = serial.split(":")[1] if ":" in serial else ""
        devices.append(
            {
                "serial": serial,
                "state": state,
                "ip": ip,
                "port": port,
                "model": model,
                "is_wireless": ":" in serial,
            }
        )
    return devices


def scan_nmap_ports(ip: str) -> List[int]:
    """Fallback opcional via nmap para descobrir portas altas abertas em um IP."""
    if not IP_REGEX.match(ip) or not shutil.which("nmap"):
        return []
    add_log("info", f"Executando varredura Nmap em {ip} (portas 30000-65535)...")
    _, out, err = run_cmd(
        ["nmap", "-p", "30000-65535", "--open", ip, "-n", "-Pn", "--min-rate", "5000", "-T4"],
        timeout=15.0,
    )
    ports: List[int] = []
    for line in out.splitlines():
        m = re.match(r"^(\d+)/tcp\s+open", line.strip())
        if m:
            ports.append(int(m.group(1)))
    if ports:
        add_log("ok", f"Nmap encontrou porta(s) em {ip}: {', '.join(map(str, ports))}")
    else:
        add_log("warn", f"Nmap não encontrou portas abertas em {ip}.", err)
    return sorted(set(ports))


def cleanup_dead_sessions() -> None:
    """Remove sessões scrcpy cujos processos já foram encerrados pelo usuário."""
    with STATE_LOCK:
        dead_ids = []
        for sid, proc in list(SESSION_PROCS.items()):
            if proc.poll() is not None:
                dead_ids.append(sid)
        for sid in dead_ids:
            info = ACTIVE_SESSIONS.pop(sid, None)
            SESSION_PROCS.pop(sid, None)
            if info:
                EVENT_LOGS.appendleft(
                    {
                        "time": datetime.now().strftime("%H:%M:%S"),
                        "level": "info",
                        "message": f"Janela scrcpy encerrada: {info['name']} ({info['target']})",
                        "detail": "",
                    }
                )


def generate_qr_svg(payload: str) -> str:
    """Gera QR Code em formato SVG puro via qrencode (nítido em qualquer zoom)."""
    code, out, err = run_cmd(["qrencode", "-t", "SVG", "-m", "2", "-l", "M", "-o", "-", payload], timeout=5.0)
    if code != 0 or "<svg" not in out:
        raise RuntimeError(f"Falha ao gerar QR Code com qrencode: {err or out}")
    idx = out.find("<svg")
    return out[idx:]


# ---------------------------------------------------------------------------
# Watcher de Pareamento Automático via QR Code
# ---------------------------------------------------------------------------


def _qr_watcher_worker(session_id: str, service_name: str, password: str, stop_event: threading.Event) -> None:
    """
    Thread em background que monitora _adb-tls-pairing._tcp via Avahi.
    Quando o Android escaneia o QR Code (WIFI:T:ADB;S:<service_name>;P:<password>;;),
    ele anuncia na rede um serviço mDNS com exatamente <service_name>.
    """
    add_log("info", f"QR Code ativo. Aguardando Android anunciar serviço '{service_name}' via mDNS...")

    while not stop_event.is_set():
        with QR_LOCK:
            if QR_SESSION["session_id"] != session_id:
                return
            if time.time() >= QR_SESSION["expires_at"]:
                QR_SESSION["active"] = False
                QR_SESSION["status"] = "expired"
                QR_SESSION["message"] = "O tempo do QR Code expirou (120s). Clique em 'Gerar novo QR' para tentar novamente."
                add_log("warn", "Sessão de pareamento por QR Code expirou.")
                return

        found = discover_mdns("_adb-tls-pairing._tcp", timeout=1.5)
        match = None
        for svc in found:
            if svc["service_name"] == service_name:
                match = svc
                break

        if match:
            ip = match["ip"]
            pair_port = match["port"]
            with QR_LOCK:
                if QR_SESSION["session_id"] != session_id:
                    return
                QR_SESSION["status"] = "pairing"
                QR_SESSION["paired_ip"] = ip
                QR_SESSION["paired_port"] = pair_port
                QR_SESSION["message"] = f"Dispositivo detectado em {ip}:{pair_port}! Executando adb pair..."

            add_log("info", f"QR escaneado! Pareando com {ip}:{pair_port}...")
            ensure_adb_server()
            rc, out, err = run_cmd(["adb", "pair", f"{ip}:{pair_port}", password], timeout=12.0)
            combined = "\n".join(x for x in [out, err] if x).strip()

            if rc == 0 and "successfully paired" in combined.lower():
                add_log("ok", f"Pareamento por QR concluído em {ip}!", combined)
                time.sleep(1.0)
                connect_port = None
                for _ in range(3):
                    con_svcs = discover_mdns("_adb-tls-connect._tcp", timeout=1.5)
                    for cs in con_svcs:
                        if cs["ip"] == ip:
                            connect_port = cs["port"]
                            break
                    if connect_port:
                        break
                    time.sleep(0.5)

                with QR_LOCK:
                    if QR_SESSION["session_id"] != session_id:
                        return
                    QR_SESSION["active"] = False
                    QR_SESSION["status"] = "paired"
                    QR_SESSION["connect_port"] = connect_port
                    QR_SESSION["raw_output"] = combined
                    if connect_port:
                        QR_SESSION["message"] = f"Pareado com sucesso! Pronto para conectar em {ip}:{connect_port}."
                    else:
                        QR_SESSION["message"] = f"Pareado com sucesso em {ip}! Atualize o radar para capturar a porta de conexão."
                return
            else:
                add_log("err", f"Falha no adb pair via QR em {ip}:{pair_port}", combined)
                with QR_LOCK:
                    if QR_SESSION["session_id"] != session_id:
                        return
                    QR_SESSION["active"] = False
                    QR_SESSION["status"] = "error"
                    QR_SESSION["raw_output"] = combined
                    QR_SESSION["message"] = f"Falha ao parear em {ip}:{pair_port}: {combined or 'Erro desconhecido'}"
                return

        stop_event.wait(0.6)


def start_qr_pairing() -> Dict[str, Any]:
    global QR_STOP_EVENT
    with QR_LOCK:
        if QR_STOP_EVENT is not None:
            QR_STOP_EVENT.set()

        session_id = uuid.uuid4().hex[:10]
        service_name = f"ADB_WIFI_{secrets.token_hex(4).upper()}"
        password = secrets.token_hex(6)
        payload = f"WIFI:T:ADB;S:{service_name};P:{password};;"
        qr_svg = generate_qr_svg(payload)
        now = time.time()
        ttl = 120.0

        QR_SESSION.update(
            {
                "active": True,
                "status": "waiting",
                "session_id": session_id,
                "service_name": service_name,
                "password": password,
                "qr_svg": qr_svg,
                "started_at": now,
                "expires_at": now + ttl,
                "message": "Aguardando você apontar a câmera do Android para o QR Code...",
                "paired_ip": None,
                "paired_port": None,
                "connect_port": None,
                "raw_output": "",
            }
        )
        stop_event = threading.Event()
        QR_STOP_EVENT = stop_event

    worker = threading.Thread(
        target=_qr_watcher_worker,
        args=(session_id, service_name, password, stop_event),
        daemon=True,
    )
    worker.start()
    return get_qr_status()


def cancel_qr_pairing() -> Dict[str, Any]:
    global QR_STOP_EVENT
    with QR_LOCK:
        if QR_STOP_EVENT is not None:
            QR_STOP_EVENT.set()
            QR_STOP_EVENT = None
        QR_SESSION["active"] = False
        if QR_SESSION["status"] == "waiting":
            QR_SESSION["status"] = "cancelled"
            QR_SESSION["message"] = "Pareamento por QR Code cancelado."
    return get_qr_status()


def get_qr_status() -> Dict[str, Any]:
    with QR_LOCK:
        remaining = max(0, int(QR_SESSION["expires_at"] - time.time())) if QR_SESSION["active"] else 0
        return {
            "active": QR_SESSION["active"],
            "status": QR_SESSION["status"],
            "session_id": QR_SESSION["session_id"],
            "service_name": QR_SESSION["service_name"],
            "qr_svg": QR_SESSION["qr_svg"],
            "remaining_seconds": remaining,
            "message": QR_SESSION["message"],
            "paired_ip": QR_SESSION["paired_ip"],
            "paired_port": QR_SESSION["paired_port"],
            "connect_port": QR_SESSION["connect_port"],
            "raw_output": QR_SESSION["raw_output"],
        }


# ---------------------------------------------------------------------------
# Construção do Comando scrcpy 5.1 e Conexão
# ---------------------------------------------------------------------------


def build_scrcpy_command(target: str, name: str, profile: Dict[str, Any]) -> List[str]:
    mode = str(profile.get("mode") or "mirror")
    bitrate = str(profile.get("bitrate") or "6M").strip()
    max_fps = int(profile.get("max_fps") or 60)
    max_size = int(profile.get("max_size") or 0)
    turn_screen_off = bool(profile.get("turn_screen_off", True))
    stay_awake = bool(profile.get("stay_awake", True))
    uhid_keyboard = bool(profile.get("uhid_keyboard", True))
    no_audio = bool(profile.get("no_audio", False))
    video_codec = str(profile.get("video_codec") or "h264").strip()

    cmd = ["scrcpy", "-s", target]

    if mode == "mirror":
        cmd.append(f"--video-bit-rate={bitrate}")
        cmd.append(f"--max-fps={max_fps}")
        if max_size > 0:
            cmd.append(f"--max-size={max_size}")
        if turn_screen_off:
            cmd.append("--turn-screen-off")
        if stay_awake:
            cmd.append("--stay-awake")
        if uhid_keyboard:
            cmd.append("--keyboard=uhid")
        if no_audio:
            cmd.append("--no-audio")
        cmd.append(f"--window-title={name} ({target})")

    elif mode == "virtual_display":
        res = str(profile.get("new_display_res") or "").strip()
        cmd.append(f"--new-display={res}" if res else "--new-display")
        cmd.append(f"--video-bit-rate={bitrate}")
        cmd.append(f"--max-fps={max_fps}")
        if stay_awake:
            cmd.append("--stay-awake")
        if uhid_keyboard:
            cmd.append("--keyboard=uhid")
        if no_audio:
            cmd.append("--no-audio")
        cmd.append(f"--window-title={name} [Display Virtual]")

    elif mode == "camera":
        facing = str(profile.get("camera_facing") or "back")
        v4l2_sink = str(profile.get("v4l2_sink") or "").strip()
        preview = bool(profile.get("camera_preview", True))
        cmd.append("--video-source=camera")
        cmd.append(f"--camera-facing={facing}")
        cmd.append(f"--video-bit-rate={bitrate}")
        cmd.append(f"--max-fps={max_fps}")
        cmd.append(f"--video-codec={video_codec}")
        cmd.append("--no-audio")
        if v4l2_sink and Path(v4l2_sink).exists():
            cmd.append(f"--v4l2-sink={v4l2_sink}")
            if not preview:
                cmd.append("--no-video-playback")
        cmd.append(f"--window-title={name} [Webcam {facing}]")

    elif mode == "audio_only":
        cmd.append("--no-video")
        cmd.append("--no-control")
        cmd.append(f"--window-title={name} [Áudio]")

    else:
        cmd.append(f"--video-bit-rate={bitrate}")
        cmd.append(f"--max-fps={max_fps}")
        cmd.append(f"--window-title={name} ({target})")

    return cmd


def connect_and_launch(name: str, ip: str, port: int, profile: Dict[str, Any]) -> Dict[str, Any]:
    cleanup_dead_sessions()
    ensure_adb_server()
    target = f"{ip}:{port}"

    add_log("info", f"Conectando ADB em {name} ({target})...")
    rc, out, err = run_cmd(["adb", "connect", target], timeout=8.0)
    combined = "\n".join(x for x in [out, err] if x).strip()

    if rc != 0 or ("connected to" not in combined.lower() and "already connected" not in combined.lower()):
        add_log("err", f"Falha ao conectar ADB em {target}", combined)
        return {
            "ok": False,
            "error": combined or f"Não foi possível conectar em {target}.",
            "needs_pairing": True,
        }

    add_log("ok", f"ADB conectado em {name} ({target})", combined)

    # Aviso amigável caso modo camera peça /dev/video10 inexistente
    mode = str(profile.get("mode") or "mirror")
    v4l2_sink = str(profile.get("v4l2_sink") or "").strip()
    warning = ""
    if mode == "camera" and v4l2_sink and not Path(v4l2_sink).exists():
        warning = f"Dispositivo virtual {v4l2_sink} não existe (v4l2loopback). Abrindo preview em janela normal."
        add_log("warn", warning)

    cmd = build_scrcpy_command(target, name, profile)
    add_log("info", f"Iniciando scrcpy ({mode}) para {name}", " ".join(cmd))

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except Exception as exc:
        add_log("err", f"Erro ao iniciar processo scrcpy: {exc}")
        return {"ok": False, "error": str(exc)}

    # Espera breve para detectar erro imediato de inicialização (ex: flag incompatível ou device offline)
    time.sleep(0.55)
    exit_code = proc.poll()
    if exit_code is not None:
        out_p, err_p = proc.communicate(timeout=2)
        err_msg = (err_p or out_p or f"scrcpy encerrou imediatamente (código {exit_code})").strip()
        add_log("err", f"scrcpy falhou ao abrir para {name}", err_msg)
        return {"ok": False, "error": err_msg}

    session_id = uuid.uuid4().hex[:8]
    session_info = {
        "session_id": session_id,
        "name": name,
        "ip": ip,
        "port": port,
        "target": target,
        "mode": mode,
        "pid": proc.pid,
        "started_at": datetime.now().strftime("%H:%M:%S"),
        "command": " ".join(cmd),
    }

    with STATE_LOCK:
        ACTIVE_SESSIONS[session_id] = session_info
        SESSION_PROCS[session_id] = proc

    add_log("ok", f"scrcpy ativo para {name} (PID {proc.pid})")
    return {"ok": True, "session": session_info, "warning": warning}


def stop_session(session_id: str) -> bool:
    with STATE_LOCK:
        proc = SESSION_PROCS.pop(session_id, None)
        info = ACTIVE_SESSIONS.pop(session_id, None)

    if proc is not None:
        try:
            proc.terminate()
            proc.wait(timeout=2.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        if info:
            add_log("info", f"Sessão scrcpy encerrada manualmente: {info['name']} ({info['target']})")
        return True
    return False


def disconnect_target(target: str) -> Dict[str, Any]:
    # Encerra eventuais sessões scrcpy vinculadas a esse target
    with STATE_LOCK:
        matching_ids = [sid for sid, info in ACTIVE_SESSIONS.items() if info["target"] == target]
    for sid in matching_ids:
        stop_session(sid)

    rc, out, err = run_cmd(["adb", "disconnect", target], timeout=5.0)
    combined = "\n".join(x for x in [out, err] if x).strip()
    add_log("info" if rc == 0 else "warn", f"ADB disconnect {target}", combined)
    return {"ok": rc == 0, "output": combined}


# ---------------------------------------------------------------------------
# Montagem do Estado Unificado (GET /api/state)
# ---------------------------------------------------------------------------


def build_state(run_discovery: bool = True) -> Dict[str, Any]:
    cleanup_dead_sessions()
    saved_devices = ensure_config()
    mdns_connect = discover_mdns("_adb-tls-connect._tcp", timeout=1.5) if run_discovery else get_cached_mdns()
    adb_connected = list_adb_connected()

    # Índices por IP
    mdns_by_ip: Dict[str, List[Dict[str, Any]]] = {}
    for svc in mdns_connect:
        mdns_by_ip.setdefault(svc["ip"], []).append(svc)

    adb_by_ip: Dict[str, Dict[str, str]] = {}
    for ad in adb_connected:
        if ad["is_wireless"] and ad["ip"]:
            adb_by_ip[ad["ip"]] = ad

    with STATE_LOCK:
        sessions_list = list(ACTIVE_SESSIONS.values())
        logs_list = list(EVENT_LOGS)[:60]

    sessions_by_ip: Dict[str, List[Dict[str, Any]]] = {}
    for s in sessions_list:
        sessions_by_ip.setdefault(s["ip"], []).append(s)

    saved_ips = set()
    enriched_saved: List[Dict[str, Any]] = []
    now_iso = datetime.now().isoformat(timespec="seconds")
    now_ts = time.time()
    config_dirty = False

    for dev in saved_devices:
        ip = dev["ip"]
        saved_ips.add(ip)
        mdns_hits = mdns_by_ip.get(ip, [])
        adb_hit = adb_by_ip.get(ip)
        active_sess = sessions_by_ip.get(ip, [])

        detected_ports = sorted({h["port"] for h in mdns_hits})
        if adb_hit and adb_hit["port"].isdigit():
            p = int(adb_hit["port"])
            if p not in detected_ports:
                detected_ports.insert(0, p)

        if active_sess:
            status = "mirroring"
        elif adb_hit and adb_hit["state"] == "device":
            status = "connected"
        elif detected_ports:
            status = "online"
        else:
            status = "offline"

        if status in ("mirroring", "connected", "online"):
            prev_ts = float(dev.get("last_active_ts") or 0)
            if now_ts - prev_ts >= 60:
                dev["last_active_at"] = now_iso
                dev["last_active_ts"] = int(now_ts)
                config_dirty = True
        if adb_hit and adb_hit.get("model") and dev.get("model") != adb_hit["model"]:
            dev["model"] = adb_hit["model"]
            config_dirty = True

        enriched_saved.append(
            {
                **dev,
                "saved": True,
                "status": status,
                "detected_ports": detected_ports,
                "suggested_port": detected_ports[0] if detected_ports else None,
                "adb_serial": adb_hit["serial"] if adb_hit else None,
                "adb_model": adb_hit["model"] if adb_hit else "",
                "sessions": active_sess,
            }
        )

    if config_dirty:
        try:
            save_devices(saved_devices)
        except Exception:
            pass

    # Ordena: 1o ativos (mirroring -> connected -> online) -> 2o mais recentemente ativos
    status_rank = {"mirroring": 0, "connected": 1, "online": 2, "offline": 3}
    enriched_saved.sort(
        key=lambda d: (
            status_rank.get(d.get("status", "offline"), 9),
            -float(d.get("last_active_ts") or 0),
            (d.get("name") or "").lower(),
        )
    )

    # Dispositivos encontrados via mDNS que ainda não estão salvos em devices.json
    discovered_unsaved: List[Dict[str, Any]] = []
    saved_by_model = {
        str(d.get("model") or "").strip().lower(): d
        for d in enriched_saved
        if str(d.get("model") or "").strip()
    }
    for ip, hits in mdns_by_ip.items():
        if ip in saved_ips:
            continue
        first = hits[0]
        ports = sorted({h["port"] for h in hits})
        display_name = first["friendly_name"] or f"Android ({ip.split('.')[-1]})"
        disc_model = adb_by_ip[ip]["model"] if ip in adb_by_ip else ""
        matched_dev = saved_by_model.get(disc_model.lower()) if disc_model else None
        discovered_unsaved.append(
            {
                "id": f"mdns-{ip.replace('.', '-')}",
                "name": display_name,
                "ip": ip,
                "icon": "phone",
                "notes": f"Descoberto via mDNS ({first['service_name']})",
                "profile": dict(DEFAULT_PROFILE),
                "saved": False,
                "status": "online",
                "detected_ports": ports,
                "suggested_port": ports[0],
                "adb_serial": adb_by_ip[ip]["serial"] if ip in adb_by_ip else None,
                "adb_model": disc_model,
                "matched_saved_id": matched_dev["id"] if matched_dev else None,
                "matched_saved_name": matched_dev["name"] if matched_dev else None,
                "sessions": sessions_by_ip.get(ip, []),
            }
        )

    return {
        "server": {
            "host": DEFAULT_HOST,
            "port": DEFAULT_PORT,
            "timestamp": datetime.now().strftime("%H:%M:%S"),
            "deps": check_dependencies(),
            "v4l2_available": Path("/dev/video10").exists(),
        },
        "devices": enriched_saved,
        "discovered": discovered_unsaved,
        "sessions": sessions_list,
        "adb_connected": adb_connected,
        "qr": get_qr_status(),
        "logs": logs_list,
    }


def ensure_target_connected(name: str, ip: str, port_raw: str = "") -> Tuple[Optional[str], Optional[str]]:
    """Garante conexão ADB para (ip, port) e retorna (target, erro)."""
    if not IP_REGEX.match(ip):
        return None, "IP inválido."
    ensure_adb_server()

    # 1) Verifica se já há conexão ADB ativa para este IP
    for ad in list_adb_connected():
        if ad["is_wireless"] and ad["ip"] == ip and ad["state"] == "device":
            return ad["serial"], None

    # 2) Resolve porta: explícita -> cache mDNS -> scan mDNS ao vivo
    port: Optional[int] = int(port_raw) if str(port_raw).isdigit() else None
    if not port:
        cached = [h for h in get_cached_mdns() if h["ip"] == ip]
        if cached:
            port = cached[0]["port"]
    if not port:
        hits = [h for h in discover_mdns("_adb-tls-connect._tcp", timeout=1.6) if h["ip"] == ip]
        if hits:
            port = hits[0]["port"]
    if not port:
        return None, f"Nenhuma porta ADB ativa encontrada para {name} ({ip}). Verifique Depuração por Wi-Fi."

    target = f"{ip}:{port}"
    rc, out, err = run_cmd(["adb", "connect", target], timeout=10.0)
    combined = "\n".join(x for x in [out, err] if x).strip()
    if rc != 0 or ("connected" not in combined.lower() and "already connected" not in combined.lower()):
        return None, combined or f"Falha ao conectar ADB em {target}."
    return target, None


def run_device_action(name: str, ip: str, port_raw: str, action: str) -> Dict[str, Any]:
    target, err = ensure_target_connected(name, ip, port_raw)
    if err or not target:
        return {"ok": False, "error": err or "Dispositivo não conectado."}

    if action == "wakeup":
        rc, out, serr = run_cmd(["adb", "-s", target, "shell", "input", "keyevent", "KEYCODE_WAKEUP"], timeout=8.0)
        if rc == 0:
            add_log("ok", f"Tela acordada em {name} ({target})")
            return {"ok": True, "message": f"☀️ Tela acordada em {name}!"}
        return {"ok": False, "error": serr or out or "Falha ao acordar tela."}

    if action == "media_scan":
        script = (
            "content call --uri content://media/external/file --method scan_volume --arg external_primary >/dev/null 2>&1 || true; "
            "for vol in /storage/[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]-*; do "
            "[ -d \"$vol\" ] || continue; "
            "vid=$(basename \"$vol\" | tr 'A-F' 'a-f'); "
            "content call --uri content://media/external/file --method scan_volume --arg \"$vid\" >/dev/null 2>&1 || true; "
            "echo \"scanned:$vid\"; "
            "done; echo \"scanned:external_primary\""
        )
        rc, out, serr = run_cmd(["adb", "-s", target, "shell", script], timeout=45.0)
        if rc == 0:
            vols = [ln.split(":", 1)[1] for ln in out.splitlines() if ln.startswith("scanned:")]
            add_log("ok", f"MediaStore reescaneado em {name} ({', '.join(vols) or 'ok'})")
            return {"ok": True, "message": f"🔄 MediaStore atualizado em {name} ({', '.join(vols) or 'interno + SD'})!"}
        return {"ok": False, "error": serr or out or "Falha ao reescanear MediaStore."}

    if action == "screenshot":
        posts_dir = Path.home() / "Imagens" / "Posts"
        posts_dir.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", name).strip("_") or "Android"
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_file = posts_dir / f"Android_{slug}_{ts}.png"
        try:
            proc = subprocess.run(
                ["adb", "-s", target, "exec-out", "screencap", "-p"],
                capture_output=True,
                timeout=15.0,
            )
            if proc.returncode != 0 or len(proc.stdout) < 1000 or not proc.stdout.startswith(b"\x89PNG"):
                msg = proc.stderr.decode(errors="ignore").strip() or "Captura vazia (app pode estar bloqueando screenshot com FLAG_SECURE)."
                add_log("err", f"Falha ao capturar screenshot de {name}", msg)
                return {"ok": False, "error": msg}
            out_file.write_bytes(proc.stdout)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

        copied = False
        if shutil.which("wl-copy"):
            try:
                cp = subprocess.Popen(
                    ["wl-copy", "--type", "image/png"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                )
                assert cp.stdin is not None
                cp.stdin.write(proc.stdout)
                cp.stdin.close()
                copied = True
            except Exception:
                copied = False

        add_log("ok", f"Screenshot salvo: {out_file.name}", str(out_file))
        return {
            "ok": True,
            "path": str(out_file),
            "filename": out_file.name,
            "copied_clipboard": copied,
            "message": f"📸 Print salvo em ~/Imagens/Posts/{out_file.name}" + (" (copiado pro clipboard!)" if copied else ""),
        }

    return {"ok": False, "error": f"Ação desconhecida: {action}"}


# ---------------------------------------------------------------------------
# Manipulador HTTP (API REST + Arquivos Estáticos)
# ---------------------------------------------------------------------------


class ADBRequestHandler(BaseHTTPRequestHandler):
    server_version = "ADBWirelessManager/2.0"

    def log_message(self, format: str, *args: Any) -> None:
        # Silencia log ruidoso por polling no stdout; erros reais vão para EVENT_LOGS
        return

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(min(length, 1_000_000))
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _serve_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/") or "index.html"
        target = (WEB_DIR / clean).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
            self._send_json({"error": "Arquivo não encontrado"}, HTTPStatus.NOT_FOUND)
            return
        mime, _ = mimetypes.guess_type(str(target))
        content = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(content)

    # ---- GET ----
    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/api/health":
            self._send_json({"ok": True, "service": "adb-wireless-manager", "version": "2.0"})
            return

        if path == "/api/state":
            fast = qs.get("fast", ["0"])[0] == "1"
            self._send_json(build_state(run_discovery=not fast))
            return

        if path == "/api/pair/qr/status":
            self._send_json(get_qr_status())
            return

        if path == "/api/pair/detect-port":
            target_ip = (qs.get("ip", [""])[0] or "").strip()
            services = discover_mdns("_adb-tls-pairing._tcp", timeout=2.0)
            if target_ip:
                services.sort(key=lambda s: (0 if s["ip"] == target_ip else 1, s["ip"]))
            self._send_json({"ok": True, "services": services})
            return

        if not path.startswith("/api/"):
            self._serve_static(path)
            return

        self._send_json({"error": f"Endpoint GET desconhecido: {path}"}, HTTPStatus.NOT_FOUND)

    # ---- POST ----
    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        # Upload binário de APK (antes do _read_json_body!)
        if path == "/api/device/install-apk":
            ip = (qs.get("ip") or [""])[0].strip()
            port_raw = (qs.get("port") or [""])[0].strip()
            name = (qs.get("name") or ["Android"])[0].strip()
            raw_fname = (qs.get("filename") or ["app.apk"])[0].strip()
            safe_fname = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(raw_fname).name) or "app.apk"
            if not safe_fname.lower().endswith(".apk"):
                self._send_json({"ok": False, "error": "Envie um arquivo .apk válido."}, HTTPStatus.BAD_REQUEST)
                return

            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0 or length > 450 * 1024 * 1024:
                self._send_json({"ok": False, "error": "Tamanho do APK inválido (máx. 450 MB)."}, HTTPStatus.BAD_REQUEST)
                return

            tmp_dir = Path("/tmp/adb_apk_uploads")
            tmp_dir.mkdir(parents=True, exist_ok=True)
            tmp_apk = tmp_dir / f"{secrets.token_hex(4)}_{safe_fname}"
            try:
                remaining = length
                with open(tmp_apk, "wb") as fh:
                    while remaining > 0:
                        chunk = self.rfile.read(min(remaining, 256 * 1024))
                        if not chunk:
                            break
                        fh.write(chunk)
                        remaining -= len(chunk)

                target, err = ensure_target_connected(name, ip, port_raw)
                if err or not target:
                    self._send_json({"ok": False, "error": err or "Dispositivo não conectado."}, HTTPStatus.BAD_GATEWAY)
                    return

                add_log("info", f"Instalando APK {safe_fname} em {name} ({target})...")
                rc, out, serr = run_cmd(["adb", "-s", target, "install", "-r", str(tmp_apk)], timeout=180.0)
                combined = "\n".join(x for x in [out, serr] if x).strip()
                if rc == 0 and "success" in combined.lower():
                    add_log("ok", f"APK {safe_fname} instalado em {name}!", combined)
                    self._send_json({"ok": True, "message": f"📦 {safe_fname} instalado com sucesso em {name}!", "output": combined})
                else:
                    add_log("err", f"Falha ao instalar APK {safe_fname} em {name}", combined)
                    self._send_json({"ok": False, "error": combined or "Falha no adb install.", "output": combined}, HTTPStatus.BAD_GATEWAY)
            finally:
                try:
                    if tmp_apk.exists():
                        tmp_apk.unlink()
                except OSError:
                    pass
            return

        body = self._read_json_body()

        if path == "/api/device/action":
            ip = str(body.get("ip") or "").strip()
            port_raw = str(body.get("port") or "").strip()
            name = str(body.get("name") or "Android").strip()
            action = str(body.get("action") or "").strip()
            res = run_device_action(name, ip, port_raw, action)
            self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_GATEWAY)
            return

        if path == "/api/devices/update-ip":
            dev_id = str(body.get("device_id") or "").strip()
            new_ip = str(body.get("new_ip") or "").strip()
            if not dev_id or not IP_REGEX.match(new_ip):
                self._send_json({"ok": False, "error": "device_id ou novo IP inválido."}, HTTPStatus.BAD_REQUEST)
                return
            devices = ensure_config()
            target_dev = next((d for d in devices if d["id"] == dev_id), None)
            if not target_dev:
                self._send_json({"ok": False, "error": "Dispositivo salvo não encontrado."}, HTTPStatus.NOT_FOUND)
                return
            old_ip = target_dev["ip"]
            # Remove eventual card duplicado que já tinha o new_ip (exceto o proprio)
            devices = [d for d in devices if d["id"] == dev_id or d["ip"] != new_ip]
            for d in devices:
                if d["id"] == dev_id:
                    d["ip"] = new_ip
                    d["last_active_at"] = datetime.now().isoformat(timespec="seconds")
                    d["last_active_ts"] = int(time.time())
                    break
            save_devices(devices)
            add_log("ok", f"IP atualizado (Anti-DHCP): {target_dev['name']} ({old_ip} → {new_ip})")
            self._send_json({"ok": True, "message": f"IP de {target_dev['name']} atualizado: {old_ip} → {new_ip}!"})
            return

        if path == "/api/scan":
            ip = str(body.get("ip") or "").strip()
            use_nmap = bool(body.get("use_nmap", False))
            mdns = discover_mdns("_adb-tls-connect._tcp", timeout=2.0)
            nmap_ports = scan_nmap_ports(ip) if (use_nmap and IP_REGEX.match(ip)) else []
            if nmap_ports:
                update_mdns_cache([
                    {"ip": ip, "port": p, "service_name": "nmap", "friendly_name": f"Android ({ip.split('.')[-1]})"}
                    for p in nmap_ports
                ])
            self._send_json(
                {
                    "ok": True,
                    "mdns": mdns,
                    "nmap_ports": nmap_ports,
                    "state": build_state(run_discovery=False),
                }
            )
            return

        if path == "/api/devices":
            name = str(body.get("name") or "").strip()
            ip = str(body.get("ip") or "").strip()
            dev_id = str(body.get("id") or "").strip()
            icon = str(body.get("icon") or ("tablet" if "tablet" in name.lower() else "phone")).strip()
            notes = str(body.get("notes") or "").strip()
            profile = _merge_profile(body.get("profile"))

            if not name:
                self._send_json({"ok": False, "error": "Informe o nome do dispositivo."}, HTTPStatus.BAD_REQUEST)
                return
            if not IP_REGEX.match(ip):
                self._send_json({"ok": False, "error": "Endereço IP inválido (ex: 192.168.0.71)."}, HTTPStatus.BAD_REQUEST)
                return

            devices = ensure_config()
            updated = False
            for idx, existing in enumerate(devices):
                if (dev_id and existing["id"] == dev_id) or (not dev_id and existing["ip"] == ip):
                    devices[idx] = {
                        **existing,
                        "id": existing["id"],
                        "name": name,
                        "ip": ip,
                        "icon": icon,
                        "notes": notes,
                        "profile": profile,
                    }
                    updated = True
                    dev_id = existing["id"]
                    break

            if not updated:
                dev_id = _slug_id(name, ip)
                while any(d["id"] == dev_id for d in devices):
                    dev_id = f"{dev_id}-{secrets.token_hex(2)}"
                devices.append(
                    {
                        "id": dev_id,
                        "name": name,
                        "ip": ip,
                        "icon": icon,
                        "notes": notes,
                        "profile": profile,
                    }
                )

            save_devices(devices)
            add_log("ok", f"Dispositivo {'atualizado' if updated else 'adicionado'}: {name} ({ip})")
            self._send_json({"ok": True, "id": dev_id, "devices": devices})
            return

        if path == "/api/connect":
            name = str(body.get("name") or "Android").strip()
            ip = str(body.get("ip") or "").strip()
            port_raw = str(body.get("port") or "").strip()
            profile = _merge_profile(body.get("profile"))
            device_id = str(body.get("device_id") or "").strip()

            if not IP_REGEX.match(ip):
                self._send_json({"ok": False, "error": "IP inválido."}, HTTPStatus.BAD_REQUEST)
                return

            # Se porta não foi informada, tenta resolver via ADB já conectado -> cache mDNS -> scan mDNS ao vivo
            port: Optional[int] = int(port_raw) if port_raw.isdigit() else None
            if not port:
                for ad in list_adb_connected():
                    if ad["is_wireless"] and ad["ip"] == ip and ad["port"].isdigit():
                        port = int(ad["port"])
                        break
            if not port:
                cached_hits = [h for h in get_cached_mdns() if h["ip"] == ip]
                if cached_hits:
                    port = cached_hits[0]["port"]
            if not port:
                hits = [h for h in discover_mdns("_adb-tls-connect._tcp", timeout=1.6) if h["ip"] == ip]
                if hits:
                    port = hits[0]["port"]
            if not port:
                self._send_json(
                    {
                        "ok": False,
                        "error": f"Nenhuma porta ADB ativa encontrada para {name} ({ip}). Verifique se 'Depuração por Wi-Fi' está ligada ou use Scan Nmap / porta manual.",
                        "needs_port": True,
                    },
                    HTTPStatus.BAD_REQUEST,
                )
                return

            # Persiste preferências de perfil se for um dispositivo salvo
            if device_id:
                devices = ensure_config()
                for d in devices:
                    if d["id"] == device_id:
                        d["profile"] = profile
                        save_devices(devices)
                        break

            res = connect_and_launch(name, ip, port, profile)
            self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_GATEWAY)
            return

        if path == "/api/session/stop":
            sid = str(body.get("session_id") or "").strip()
            ok = stop_session(sid)
            self._send_json({"ok": ok})
            return

        if path == "/api/disconnect":
            target = str(body.get("target") or "").strip()
            if not target:
                self._send_json({"ok": False, "error": "Target ausente."}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json(disconnect_target(target))
            return

        if path == "/api/pair/qr/start":
            try:
                status = start_qr_pairing()
                self._send_json({"ok": True, **status})
            except Exception as exc:
                add_log("err", "Erro ao iniciar pareamento por QR Code", str(exc))
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path == "/api/pair/qr/cancel":
            self._send_json({"ok": True, **cancel_qr_pairing()})
            return

        if path == "/api/pair/code":
            name = str(body.get("name") or "Android").strip()
            ip = str(body.get("ip") or "").strip()
            port_digits = re.sub(r"\D+", "", str(body.get("port") or ""))
            code_digits = re.sub(r"\D+", "", str(body.get("code") or ""))

            if not IP_REGEX.match(ip):
                self._send_json({"ok": False, "error": "IP inválido. Confira o IP exibido em Depuração por Wi-Fi."}, HTTPStatus.BAD_REQUEST)
                return
            if not port_digits:
                self._send_json({"ok": False, "error": "Informe a Porta de Pareamento (5 dígitos)."}, HTTPStatus.BAD_REQUEST)
                return
            if len(code_digits) != 6:
                self._send_json({"ok": False, "error": "O Código de Pareamento precisa ter exatamente 6 dígitos."}, HTTPStatus.BAD_REQUEST)
                return

            ensure_adb_server()
            target = f"{ip}:{port_digits}"
            add_log("info", f"Executando adb pair em {name} ({target})...")
            rc, out, err = run_cmd(["adb", "pair", target, code_digits], timeout=12.0)
            combined = "\n".join(x for x in [out, err] if x).strip()

            if rc == 0 and "successfully paired" in combined.lower():
                add_log("ok", f"{name} pareado com sucesso via código!", combined)
                time.sleep(0.8)
                connect_port = None
                for h in discover_mdns("_adb-tls-connect._tcp", timeout=1.6):
                    if h["ip"] == ip:
                        connect_port = h["port"]
                        break
                self._send_json(
                    {
                        "ok": True,
                        "message": f"{name} pareado com sucesso!",
                        "output": combined,
                        "ip": ip,
                        "connect_port": connect_port,
                    }
                )
            else:
                add_log("err", f"Falha no pareamento manual de {name} ({target})", combined)
                self._send_json(
                    {
                        "ok": False,
                        "error": combined or "Falha ao parear. Confira se a janela de código ainda está aberta no Android.",
                        "output": combined,
                    },
                    HTTPStatus.BAD_GATEWAY,
                )
            return

        if path == "/api/logs/clear":
            with STATE_LOCK:
                EVENT_LOGS.clear()
            self._send_json({"ok": True})
            return

        self._send_json({"error": f"Endpoint POST desconhecido: {path}"}, HTTPStatus.NOT_FOUND)

    # ---- DELETE ----
    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path.startswith("/api/devices/"):
            dev_id = urllib.parse.unquote(path.split("/api/devices/", 1)[1]).strip()
            devices = ensure_config()
            new_list = [d for d in devices if d["id"] != dev_id]
            if len(new_list) == len(devices):
                self._send_json({"ok": False, "error": "Dispositivo não encontrado."}, HTTPStatus.NOT_FOUND)
                return
            save_devices(new_list)
            add_log("info", f"Dispositivo removido: {dev_id}")
            self._send_json({"ok": True, "devices": new_list})
            return

        self._send_json({"error": f"Endpoint DELETE desconhecido: {path}"}, HTTPStatus.NOT_FOUND)


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description="ADB Wireless Manager v2 — Servidor Local")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()

    ensure_config()
    ensure_adb_server()
    add_log("ok", f"Servidor ADB Wireless Manager v2 iniciado em http://{args.host}:{args.port}")

    ThreadingHTTPServer.allow_reuse_address = True
    httpd = ThreadingHTTPServer((args.host, args.port), ADBRequestHandler)

    def _shutdown(signum: int, _frame: Any) -> None:
        cancel_qr_pairing()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    print(f"ADB Wireless Manager v2 rodando em http://{args.host}:{args.port}", flush=True)
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
