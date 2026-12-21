"""PS5 (DDP/UDP 9302 + ps5-wake), Switch e notebook (monitoramento por ping/TCP). Estados reais ou honestos."""
from __future__ import annotations

import shlex
import socket
import threading
import time

from . import netutil

CFG_WAIT = "AGUARDANDO CONFIGURAÇÃO"
DDP_PORT = 9302


def ps5_state(ip: str, timeout: float = 1.5) -> dict:
    """Pergunta ao PS5 por DDP (UDP 9302): 'HTTP/1.1 200 Ok' = ligado · '620 Server Standby' = modo repouso · mudo = offline."""
    msg = b"SRCH * HTTP/1.1\ndevice-discovery-protocol-version:00030010\n\n"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(timeout)
            s.sendto(msg, (ip, DDP_PORT))
            data, _ = s.recvfrom(2048)
    except (socket.timeout, OSError):
        return {"estado": "OFFLINE", "motivo": "sem resposta DDP (desligado de verdade ou fora da rede)"}
    first = data.decode("utf-8", "replace").splitlines()[0] if data else ""
    if " 200" in first:
        return {"estado": "ONLINE"}
    if " 620" in first:
        return {"estado": "REPOUSO"}
    return {"estado": "OFFLINE", "motivo": f"resposta DDP inesperada: {first[:60]}"}


class Devices:
    def __init__(self, cfg):
        self.cfg = cfg
        self._cache = {"ts": 0.0, "v": None}
        self._lock = threading.Lock()

    def ps5_wake(self) -> dict:
        c = self.cfg
        if not c.ps5_ip or not c.ps5_wake_cmd:
            return {"ok": False, "estado": CFG_WAIT, "detalhe": "defina CC_PS5_IP e CC_PS5_WAKE_CMD (comando do ps5-wake)"}
        st = ps5_state(c.ps5_ip)
        if st["estado"] == "ONLINE":
            return {"ok": True, "detalhe": "o PS5 já está ligado"}
        code, out = netutil.run(shlex.split(c.ps5_wake_cmd), timeout=20)      # comando vem do .env, não da requisição
        self._cache["ts"] = 0
        return {"ok": code == 0, "detalhe": "comando ps5-wake enviado" if code == 0 else f"ps5-wake falhou ({code}): {out[:200]}"}

    def _probe(self, ip: str, ports: tuple) -> dict:
        r = netutil.reachability(ip, ports)
        return {"estado": "ONLINE" if r["online"] else "OFFLINE", "metodo": r["metodo"], "ms": r["ms"]}

    def status(self) -> dict:
        """Cache de 5 s: vários painéis abertos não multiplicam pings na Pi."""
        with self._lock:
            if self._cache["v"] and time.time() - self._cache["ts"] < 5:
                return self._cache["v"]
            c = self.cfg
            wait = {"estado": CFG_WAIT}
            out = {
                "ps5": ps5_state(c.ps5_ip) if c.ps5_ip else wait,
                "switch": self._probe(c.switch_ip, (80, 443)) if c.switch_ip else wait,
                "notebook": self._probe(c.notebook_ip, (22, 443)) if c.notebook_ip else wait,
            }
            if out["switch"]["estado"] == "OFFLINE":
                out["switch"]["motivo"] = "sem resposta (o Switch em repouso desconecta do Wi-Fi)"
            out["notebook"]["nome"] = c.notebook_name
            out["ps5"]["pode_acordar"] = bool(c.ps5_wake_cmd)
            self._cache.update(ts=time.time(), v=out)
            return out
