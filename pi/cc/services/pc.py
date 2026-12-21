"""Desktop Windows: telemetria recebida (POST do windows_agent.py), status, Wake-on-LAN e desligamento via SSH."""
from __future__ import annotations

import math
import threading
import time
from pathlib import Path
from typing import Optional

from . import netutil

CFG_WAIT = "AGUARDANDO CONFIGURAÇÃO"


def _num(v, lo: float, hi: float) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or math.isnan(v) or math.isinf(v):
        return None
    return round(float(v), 2) if lo <= v <= hi else None


def _txt(v, n: int = 64) -> Optional[str]:
    return v.strip()[:n] if isinstance(v, str) and v.strip() else None


def clean_payload(obj) -> dict:
    """Lista branca estrita: só campos conhecidos, tipos e faixas válidos. Lança ValueError se não for um objeto."""
    if not isinstance(obj, dict):
        raise ValueError("JSON deve ser um objeto")
    cpu, ram, gpu, net = (obj.get(k) if isinstance(obj.get(k), dict) else {} for k in ("cpu", "ram", "gpu", "net"))
    out = {
        "host": _txt(obj.get("host")), "uptime_s": _num(obj.get("uptime_s"), 0, 3.2e8),
        "cpu": {"percent": _num(cpu.get("percent"), 0, 100), "temp_c": _num(cpu.get("temp_c"), -20, 150),
                "freq_mhz": _num(cpu.get("freq_mhz"), 0, 10000), "nome": _txt(cpu.get("nome"), 80)},
        "ram": {"percent": _num(ram.get("percent"), 0, 100), "usada_gb": _num(ram.get("usada_gb"), 0, 4096),
                "total_gb": _num(ram.get("total_gb"), 0, 4096)},
        "gpu": {"nome": _txt(gpu.get("nome"), 80), "percent": _num(gpu.get("percent"), 0, 100),
                "temp_c": _num(gpu.get("temp_c"), -20, 150), "vram_usada_mb": _num(gpu.get("vram_usada_mb"), 0, 1e6),
                "vram_total_mb": _num(gpu.get("vram_total_mb"), 0, 1e6), "potencia_w": _num(gpu.get("potencia_w"), 0, 2000)} if gpu else None,
        "rede": {"rx_bps": _num(net.get("rx_bps"), 0, 1e12), "tx_bps": _num(net.get("tx_bps"), 0, 1e12)},
    }
    return out


class PCService:
    def __init__(self, cfg):
        self.cfg = cfg
        self._lock = threading.Lock()
        self._data: Optional[dict] = None
        self._ts = 0.0
        self._reach = {"ts": 0.0, "v": None}

    # ------------------------------------------------------------ telemetria
    def ingest(self, obj) -> None:
        data = clean_payload(obj)
        with self._lock:
            self._data, self._ts = data, time.time()

    def telemetry(self) -> dict:
        with self._lock:
            data, ts = self._data, self._ts
        if data is None:
            return {"recebido": False, "online": False, "estado": CFG_WAIT if not self.cfg.tokens["pc"] else "OFFLINE",
                    "motivo": "nenhuma telemetria recebida ainda (windows_agent.py não rodou ou CC_PC_TOKEN não definido)"}
        age = time.time() - ts
        fresh = age <= self.cfg.pc_stale_s
        return {"recebido": True, "online": fresh, "estado": "ONLINE" if fresh else "OFFLINE",
                "idade_s": round(age, 1), "dados": data if fresh else None, "ultimo_visto": ts}

    # ------------------------------------------------------------ status
    def status(self) -> dict:
        t = self.telemetry()
        if t["online"]:
            return {"estado": "ONLINE", "metodo": "telemetria", "ms": None, "idade_s": t["idade_s"]}
        if not self.cfg.pc_ip:
            if t["recebido"]:
                return {"estado": "OFFLINE", "metodo": None, "ms": None}
            return {"estado": CFG_WAIT, "motivo": "defina CC_PC_IP (e CC_PC_MAC para ligar)"}
        r = self._reach
        if time.time() - r["ts"] > 4 or r["v"] is None:
            r["v"] = netutil.reachability(self.cfg.pc_ip, (self.cfg.pc_ssh_port, 3389, 445))
            r["ts"] = time.time()
        v = r["v"]
        return {"estado": "ONLINE" if v["online"] else "OFFLINE", "metodo": v["metodo"], "ms": v["ms"],
                "obs": "ligado, mas sem telemetria (windows_agent.py parado?)" if v["online"] else None}

    # ------------------------------------------------------------ ações
    def wake(self) -> dict:
        if not self.cfg.pc_mac:
            return {"ok": False, "estado": CFG_WAIT, "detalhe": "defina CC_PC_MAC no .env"}
        try:
            netutil.wake_on_lan(self.cfg.pc_mac, self.cfg.pc_broadcast)
        except (ValueError, OSError) as e:
            return {"ok": False, "detalhe": f"falha ao enviar pacote WoL: {e}"}
        self._reach["ts"] = 0
        return {"ok": True, "detalhe": "pacote Wake-on-LAN enviado (o PC leva alguns segundos para responder)"}

    def shutdown(self) -> dict:
        c = self.cfg
        if not (c.pc_ip and c.pc_ssh_user and c.pc_ssh_key):
            return {"ok": False, "estado": CFG_WAIT, "detalhe": "defina CC_PC_IP, CC_PC_SSH_USER e CC_PC_SSH_KEY"}
        known = Path(c.data_dir) / "known_hosts"
        args = ["ssh", "-i", c.pc_ssh_key, "-p", str(c.pc_ssh_port), "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={known}",
                f"{c.pc_ssh_user}@{c.pc_ip}", "shutdown /s /t 10"]          # comando FIXO; nada da requisição entra aqui
        code, out = netutil.run(args, timeout=15)
        if code == 0:
            self._reach["ts"] = 0
            return {"ok": True, "detalhe": "desligamento agendado em 10 s"}
        return {"ok": False, "detalhe": f"SSH falhou (código {code}): {out[:200]}"}
