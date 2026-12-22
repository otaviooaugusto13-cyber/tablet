"""Configuração 100% por variáveis de ambiente (.env). Falha FECHADA: sem token forte a API não sobe."""
from __future__ import annotations

import ipaddress
import os
import re
from pathlib import Path
from typing import Mapping, Optional

BASE = Path(__file__).resolve().parent.parent          # pi/


class ConfigError(RuntimeError):
    pass


def load_dotenv(path: Path, env=os.environ) -> None:
    """Parser mínimo de .env (sem dependência). Variáveis já definidas no ambiente têm prioridade."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]                                  # entre aspas: vale literal (use aspas se o valor tiver ' #')
        elif v.startswith("#"):
            v = ""
        elif " #" in v:
            v = v.split(" #", 1)[0].rstrip()
        env.setdefault(k, v)


def _csv(raw: str) -> list:
    return [x.strip() for x in (raw or "").split(",") if x.strip()]


class Config:
    def __init__(self, env: Optional[Mapping[str, str]] = None):
        e = os.environ if env is None else env
        self._e = e

        def g(k: str, d: str = "") -> str:
            return (e.get(k) or d).strip()

        def i(k: str, d: int, lo: int, hi: int) -> int:
            raw = g(k)
            if not raw:
                return d
            try:
                v = int(raw)
            except ValueError as exc:
                raise ConfigError(f"{k} precisa ser inteiro") from exc
            if not lo <= v <= hi:
                raise ConfigError(f"{k} fora do intervalo {lo}..{hi}")
            return v

        def f(k: str, d: float) -> float:
            raw = g(k)
            try:
                return float(raw) if raw else d
            except ValueError as exc:
                raise ConfigError(f"{k} precisa ser número") from exc

        # ---- servidor
        self.host = g("CC_HOST", "0.0.0.0")
        self.port = i("CC_PORT", 5055, 1, 65535)
        self.threads = i("CC_THREADS", 6, 2, 16)
        self.tz = g("CC_TZ", "America/Sao_Paulo")
        self.public_url = g("CC_PUBLIC_URL").rstrip("/")
        self.serve_web = g("CC_SERVE_WEB", "1") == "1"
        self.web_dir = Path(g("CC_WEB_DIR") or (BASE.parent / "web"))
        self.data_dir = Path(g("CC_DATA_DIR") or (BASE / "data"))
        self.allowed_origins = tuple(o.rstrip("/") for o in _csv(g("CC_ALLOWED_ORIGINS")))
        if "*" in self.allowed_origins:
            raise ConfigError("CC_ALLOWED_ORIGINS não aceita '*'")

        # ---- tokens (escopos): api = tudo · hook = MacroDroid/Alexa · pc = só telemetria · drop = só Dropzone
        self.tokens = {
            "api": g("CC_API_TOKEN"), "hook": g("CC_HOOK_TOKEN"),
            "pc": g("CC_PC_TOKEN"), "drop": g("CC_DROP_TOKEN"),
        }
        if len(self.tokens["api"]) < 24:
            raise ConfigError("CC_API_TOKEN ausente ou curto (mín. 24). Gere: python3 -c \"import secrets;print(secrets.token_urlsafe(32))\"")
        seen = {}
        for scope, tok in self.tokens.items():
            if not tok:
                continue
            if len(tok) < 20:
                raise ConfigError(f"CC_{scope.upper()}_TOKEN curto (mín. 20)")
            if tok in seen:
                raise ConfigError(f"CC_{scope.upper()}_TOKEN igual ao de '{seen[tok]}': use tokens diferentes por escopo")
            seen[tok] = scope

        # ---- Desktop PC
        self.pc_ip = g("CC_PC_IP")
        self.pc_mac = g("CC_PC_MAC")
        self.pc_broadcast = g("CC_PC_BROADCAST", "255.255.255.255")
        self.pc_ssh_user = g("CC_PC_SSH_USER")
        self.pc_ssh_key = g("CC_PC_SSH_KEY")
        self.pc_ssh_port = i("CC_PC_SSH_PORT", 22, 1, 65535)
        self.pc_stale_s = i("CC_PC_STALE_S", 15, 5, 300)

        # ---- demais aparelhos
        self.ps5_ip = g("CC_PS5_IP")
        self.ps5_wake_cmd = g("CC_PS5_WAKE_CMD")          # comando completo do ps5-wake (vem do .env, nunca da requisição)
        self.switch_ip = g("CC_SWITCH_IP")
        self.notebook_ip = g("CC_NOTEBOOK_IP")
        self.notebook_name = g("CC_NOTEBOOK_NAME", "Notebook")
        self.pc_name = g("CC_PC_NAME", "PC Principal")
        self.lights_file = Path(g("CC_LIGHTS_FILE") or (self.data_dir / "lights.json"))

        # ---- Fontes reais de telemetria (agent.py rodando no PC/notebook e/ou hub). Sem URL = sem essa fonte.
        self.pc_agent_url = g("CC_PC_AGENT_URL").rstrip("/")
        self.pc_agent_token = g("CC_PC_AGENT_TOKEN")
        self.notebook_agent_url = g("CC_NOTEBOOK_AGENT_URL").rstrip("/")
        self.notebook_agent_token = g("CC_NOTEBOOK_AGENT_TOKEN")
        self.hub_url = g("CC_HUB_URL").rstrip("/")
        self.hub_viewer_token = g("CC_HUB_VIEWER_TOKEN")
        self.hub_pc_agent = g("CC_HUB_PC_AGENT", "pc-principal")
        self.hub_notebook_agent = g("CC_HUB_NOTEBOOK_AGENT", "notebook")

        # ---- Luzes: Tuya nuvem (Smart Life) e SmartThings (por luz, em lights.json: "driver")
        self.tuya_id = g("CC_TUYA_ID")
        self.tuya_secret = g("CC_TUYA_SECRET")
        self.tuya_url = g("CC_TUYA_URL") or {"us": "https://openapi.tuyaus.com", "ueaz": "https://openapi-ueaz.tuyaus.com",
                                            "eu": "https://openapi.tuyaeu.com", "cn": "https://openapi.tuyacn.com",
                                            "in": "https://openapi.tuyain.com"}.get(g("CC_TUYA_REGION", "us").lower(), "https://openapi.tuyaus.com")
        self.smartthings_token = g("CC_SMARTTHINGS_TOKEN")
        self.smartthings_url = g("CC_SMARTTHINGS_URL", "https://api.smartthings.com/v1").rstrip("/")
        self.lights_verify_s = f("CC_LIGHTS_VERIFY_S", 2.5)

        # ---- Periféricos (só aparecem com fonte real): POST /api/peripherals/report, agent.py e/ou Home Assistant
        self.periph_ttl_s = i("CC_PERIPH_TTL_S", 300, 30, 86400)
        self.ha_url = g("CC_HA_URL").rstrip("/")
        self.ha_token = g("CC_HA_TOKEN")
        self.ha_entities = []                                  # formato: entity_id|Nome|tipo  (tipo: mouse, teclado, fone, relogio, celular, outro)
        for item in _csv(g("CC_HA_ENTITIES")):
            parts = item.split("|")
            if len(parts) < 2 or not parts[0]:
                raise ConfigError(f"CC_HA_ENTITIES inválido em '{item}' (use entity_id|Nome|tipo)")
            self.ha_entities.append({"entity": parts[0], "nome": parts[1], "tipo": parts[2] if len(parts) > 2 else "outro"})

        # ---- Rede: sobrescritas opcionais (o padrão é DETECTAR pela rota padrão do sistema)
        self.gateway_override = g("CC_GATEWAY")
        self.lan_iface = g("CC_LAN_IFACE")

        # ---- Limites de alerta e aparência (editáveis em runtime pelo Admin)
        self.alert_cpu_temp = i("CC_ALERT_CPU_TEMP", 85, 40, 120)
        self.alert_gpu_temp = i("CC_ALERT_GPU_TEMP", 85, 40, 120)
        self.alert_ram = i("CC_ALERT_RAM", 90, 50, 100)
        self.alert_disk = i("CC_ALERT_DISK", 90, 50, 100)
        self.alert_pi_temp = i("CC_ALERT_PI_TEMP", 75, 40, 100)
        self.theme_default = g("CC_THEME_DEFAULT", "dark").lower()
        if self.theme_default not in ("dark", "light"):
            raise ConfigError("CC_THEME_DEFAULT deve ser dark ou light")
        self.modules_off = set(_csv(g("CC_MODULES_OFF")))      # módulos escondidos do HUD (ids: pc, notebook, luzes, ...)
        self.log_max = i("CC_LOG_MAX", 500, 50, 5000)

        # ---- OBS (WebSocket v5, roda no PC)
        self.obs_host = g("CC_OBS_HOST") or self.pc_ip
        self.obs_port = i("CC_OBS_PORT", 4455, 1, 65535)
        self.obs_password = g("CC_OBS_PASSWORD")
        self.obs_mic = g("CC_OBS_MIC_INPUT", "Mic/Aux")

        # ---- OctoPrint / Pi-hole
        self.octo_url = g("CC_OCTOPRINT_URL", "http://127.0.0.1:5000").rstrip("/")
        self.octo_key = g("CC_OCTOPRINT_API_KEY")
        self.printer_name = g("CC_PRINTER_NAME", "Elegoo Neptune 3")
        self.pla_nozzle = i("CC_PLA_NOZZLE", 200, 150, 260)
        self.pla_bed = i("CC_PLA_BED", 60, 30, 110)
        self.pihole_url = g("CC_PIHOLE_URL", "http://127.0.0.1:8080").rstrip("/")
        self.pihole_password = g("CC_PIHOLE_PASSWORD")

        # ---- Alexa (Voice Monkey) / tablet (ADB) / clima
        self.vm_token = g("CC_VOICEMONKEY_TOKEN")
        self.vm_device = g("CC_VOICEMONKEY_DEVICE")
        self.vm_url = g("CC_VOICEMONKEY_URL", "https://api-v3.voicemonkey.io/announce")
        self.vm_lang = g("CC_VOICEMONKEY_LANG", "pt-BR")
        self.adb_bin = g("CC_ADB_BIN", "adb")
        self.adb_target = g("CC_ADB_TARGET")                # ex.: 192.168.0.30:5555
        self.city = g("CC_CITY", "Itapira")
        self.lat = f("CC_LAT", -22.4358)
        self.lon = f("CC_LON", -46.8222)

        # ---- Segurança / Honeypot
        self.honeypot_on = g("CC_HONEYPOT", "1") == "1"
        try:
            self.honeypot_ports = [int(p) for p in _csv(g("CC_HONEYPOT_PORTS", "2222,2323,3389,5900,8081"))]
        except ValueError as exc:
            raise ConfigError("CC_HONEYPOT_PORTS inválido") from exc
        if any(not 1 <= p <= 65535 for p in self.honeypot_ports):
            raise ConfigError("CC_HONEYPOT_PORTS fora de 1..65535")
        self.honeypot_ignore = _csv(g("CC_HONEYPOT_IGNORE"))
        self.scan_threshold = i("CC_SCAN_THRESHOLD", 3, 2, 20)
        self.scan_window_s = i("CC_SCAN_WINDOW_S", 30, 5, 600)
        self.lan_cidr = g("CC_LAN_CIDR")

        # ---- Dropzone / VIP
        self.drop_max_mb = i("CC_DROP_MAX_MB", 100, 1, 2000)
        self.drop_quota_mb = i("CC_DROP_QUOTA_MB", 500, 10, 20000)
        self.vip_ttl_h = i("CC_VIP_TTL_H", 48, 1, 720)

        # ---- Presença (porta + Wi-Fi do celular)
        self.use_door_sensor = g("USE_DOOR_SENSOR", "false").lower() in ("1", "true", "yes", "sim")
        self.absence_timeout_s = i("ABSENCE_TIMEOUT_MINUTES", 10, 1, 1440) * 60
        self.door_window_s = i("DOOR_WINDOW_MINUTES", 5, 1, 60) * 60
        self.door_buffer_s = i("DOOR_BUFFER_SECONDS", 45, 0, 300)
        self.stale_timeout_s = i("STALE_TIMEOUT_MINUTES", 30, 0, 1440) * 60
        self.phone_local_ip = g("PHONE_LOCAL_IP")
        if self.phone_local_ip:
            try:
                ipaddress.ip_address(self.phone_local_ip)
            except ValueError as exc:
                raise ConfigError("PHONE_LOCAL_IP inválido") from exc

        # ---- Câmeras (go2rtc/MediaMTX): URL da página WebRTC de cada slot
        self.cameras = [{"slot": n, "name": g(f"CC_CAM{n}_NAME", f"Câmera {n}"), "url": g(f"CC_CAM{n}_URL")} for n in range(1, 5)]

        # ---- Termômetro de ping (latência TCP até o serviço; formato nome|host|porta)
        default_games = "Steam|store.steampowered.com|443,PSN|auth.api.sonyentertainmentnetwork.com|443," \
                        "CS2|api.steampowered.com|443,Deadlock|api.steampowered.com|443,Fortnite|www.epicgames.com|443"
        self.game_targets = []
        for item in _csv(g("CC_GAME_TARGETS", default_games)):
            parts = item.split("|")
            if len(parts) != 3 or not parts[2].isdigit():
                raise ConfigError(f"CC_GAME_TARGETS inválido em '{item}' (use Nome|host|porta)")
            self.game_targets.append({"name": parts[0], "host": parts[1], "port": int(parts[2])})

    # nada secreto aqui: usado por /api/config para o painel saber o que falta configurar
    def features(self) -> dict:
        return {
            "pc_wol": bool(self.pc_mac), "pc_ssh": bool(self.pc_ip and self.pc_ssh_user and self.pc_ssh_key),
            "pc_ip": bool(self.pc_ip), "pc_telemetria": bool(self.tokens["pc"]),
            "ps5": bool(self.ps5_ip), "ps5_wake": bool(self.ps5_ip and self.ps5_wake_cmd),
            "switch": bool(self.switch_ip), "notebook": bool(self.notebook_ip),
            "lights": self.lights_file.exists(),
            "obs": bool(self.obs_host and self.obs_password),
            "octoprint": bool(self.octo_key), "pihole": bool(self.pihole_password),
            "alexa": bool(self.vm_token and self.vm_device), "tablet_adb": bool(self.adb_target),
            "pc_agent": bool(self.pc_agent_url), "notebook_agent": bool(self.notebook_agent_url), "hub": bool(self.hub_url),
            "tuya_cloud": bool(self.tuya_id and self.tuya_secret), "smartthings": bool(self.smartthings_token),
            "home_assistant": bool(self.ha_url and self.ha_token and self.ha_entities),
            "honeypot": self.honeypot_on, "dropzone_guest": bool(self.tokens["drop"]),
        }


HOST_RE = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
