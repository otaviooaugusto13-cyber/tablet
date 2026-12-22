"""Fontes REAIS de PC e notebook, em ordem de confiança, sempre mostrando de onde veio o dado:

  PC       1) telemetria enviada pelo windows_agent.py (POST /api/pc/telemetry)
           2) agent.py do PC consultado por HTTP (CC_PC_AGENT_URL + CC_PC_AGENT_TOKEN)
           3) hub de telemetria (CC_HUB_URL, agente CC_HUB_PC_AGENT)
           4) ping/TCP (só prova que está ligado; SEM métricas)
  Notebook 2) → 3) → 4) com CC_NOTEBOOK_AGENT_URL / CC_HUB_NOTEBOOK_AGENT / CC_NOTEBOOK_IP

Sem nenhuma fonte respondendo, o estado é `offline` ou `unconfigured` e NENHUM número aparece.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Optional

import requests

from . import netutil

log = logging.getLogger("cc.services.remote")
CFG_WAIT = "AGUARDANDO CONFIGURAÇÃO"


def _n(v, lo=0.0, hi=1e12) -> Optional[float]:
    return round(float(v), 2) if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else None


def from_agent_stats(j: dict) -> dict:
    """Converte o JSON de GET /api/stats do agent.py para o formato único do HUD (campo ausente = None, nunca 0 inventado)."""
    gpu = j.get("gpu") if isinstance(j.get("gpu"), dict) else None
    net = j.get("net") if isinstance(j.get("net"), dict) else {}
    bat = j.get("battery") if isinstance(j.get("battery"), dict) else None
    return {
        "host": str(j.get("host") or "")[:60] or None, "uptime_s": None,
        "cpu": {"percent": _n(j.get("cpu"), 0, 100), "temp_c": _n(j.get("cpu_temp"), -20, 150),
                "freq_mhz": _n((j.get("cpu_clock") or 0) * 1000 if j.get("cpu_clock") else None, 0, 10000), "nome": None},
        "ram": {"percent": _n(j.get("ram"), 0, 100), "usada_gb": _n(j.get("ram_used"), 0, 4096), "total_gb": _n(j.get("ram_total"), 0, 4096)},
        "disco": {"percent": _n(j.get("disk"), 0, 100), "usado_gb": _n(j.get("disk_used"), 0, 1e6), "total_gb": _n(j.get("disk_total"), 0, 1e6)},
        "gpu": ({"nome": str(gpu.get("name") or "")[:80] or None, "percent": _n(gpu.get("percent"), 0, 100), "temp_c": _n(gpu.get("temp"), -20, 150),
                 "vram_usada_mb": None, "vram_total_mb": None, "potencia_w": None} if gpu else None),
        "rede": {"rx_bps": _n((net.get("down") or 0) * 1e6) if net.get("down") is not None else None,
                 "tx_bps": _n((net.get("up") or 0) * 1e6) if net.get("up") is not None else None},
        "bateria": ({"percent": _n(bat.get("percent"), 0, 100), "carregando": bool(bat.get("plugged"))} if bat and bat.get("percent") is not None else None),
    }


def from_hub_agent(a: dict) -> dict:
    m = a.get("metrics") or {}
    return {"host": (a.get("host") or {}).get("hostname"), "uptime_s": _n(m.get("uptime_s"), 0, 3.2e8),
            "cpu": {"percent": _n(m.get("cpu"), 0, 100), "temp_c": _n(m.get("cpu_temp"), -20, 150), "freq_mhz": None, "nome": None},
            "ram": {"percent": _n(m.get("ram"), 0, 100), "usada_gb": None, "total_gb": None},
            "disco": {"percent": _n(m.get("disk"), 0, 100), "usado_gb": None, "total_gb": None},
            "gpu": None, "rede": {"rx_bps": None, "tx_bps": None}, "bateria": None}


def from_windows_agent(d: dict) -> dict:
    out = dict(d)
    out["disco"] = {"percent": None, "usado_gb": None, "total_gb": None}
    out["bateria"] = None
    return out


class Machines:
    def __init__(self, cfg, pc, devices):
        self.cfg, self.pc, self.devices = cfg, pc, devices
        self._lock = threading.Lock()
        self._cache: dict = {}

    # ------------------------------------------------------------ fontes
    def _agent(self, url: str, token: str) -> dict:
        r = requests.get(url + "/api/stats", headers={"X-CC-Token": token} if token else {}, timeout=2.5)
        if r.status_code in (401, 403):
            raise PermissionError("o agent.py recusou o token (CC_*_AGENT_TOKEN)")
        r.raise_for_status()
        return from_agent_stats(r.json())

    def hub_fleet(self) -> dict:
        c = self.cfg
        r = requests.get(c.hub_url + "/api/v1/fleet", headers={"Authorization": f"Bearer {c.hub_viewer_token}"}, timeout=4)
        if r.status_code in (401, 403):
            raise PermissionError("o hub recusou o token de leitura (CC_HUB_VIEWER_TOKEN)")
        r.raise_for_status()
        return r.json()

    def _hub(self, agent_id: str) -> dict:
        fleet = self.hub_fleet()
        a = next((x for x in fleet.get("agents", []) if x.get("id") == agent_id), None)
        if a is None:
            raise LookupError(f"o hub não conhece o agente '{agent_id}'")
        if a.get("status") == "offline" or not a.get("metrics"):
            raise ConnectionError(f"o hub vê o agente '{agent_id}' offline")
        return from_hub_agent(a)

    def _cached(self, key: str, fn, ttl: float = 2.0):
        with self._lock:
            hit = self._cache.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
        val = fn()
        with self._lock:
            self._cache[key] = (time.time(), val)
        return val

    def _chain(self, nome: str, steps: list, ip: str, ports: tuple) -> dict:
        """steps = [(origem, fn)]; devolve o 1º que responder. Erros reais de cada tentativa vão em `tentativas`."""
        tentativas = []
        for origem, fn in steps:
            try:
                dados = fn()
                return {"estado": "online", "origem": origem, "dados": dados, "tentativas": tentativas}
            except (requests.RequestException, PermissionError, LookupError, ConnectionError, ValueError) as e:
                tentativas.append({"origem": origem, "erro": str(e) if isinstance(e, (PermissionError, LookupError, ConnectionError)) else f"{type(e).__name__}"})
        if ip:
            r = netutil.reachability(ip, ports)
            if r["online"]:
                return {"estado": "online", "origem": f"ping ({r['metodo']})", "dados": None, "ms": r["ms"], "tentativas": tentativas,
                        "obs": "ligado, mas nenhuma fonte de métricas respondeu"}
            tentativas.append({"origem": "ping", "erro": f"{ip} não respondeu a ping nem a TCP"})
            return {"estado": "offline", "motivo": f"{nome}: sem resposta em nenhuma fonte", "tentativas": tentativas}
        if not tentativas:
            return {"estado": "unconfigured", "motivo": f"nenhuma fonte configurada para {nome}", "tentativas": []}
        return {"estado": "offline", "motivo": f"{nome}: nenhuma fonte respondeu", "tentativas": tentativas}

    # ------------------------------------------------------------ PC
    def pc_card(self) -> dict:
        c = self.cfg

        def telemetria():
            t = self.pc.telemetry()
            if not t["online"]:
                raise ConnectionError("windows_agent não enviou dados nos últimos %ds" % c.pc_stale_s if t["recebido"] else "windows_agent nunca enviou dados")
            return from_windows_agent(t["dados"])
        steps = []
        if c.tokens["pc"]:
            steps.append(("windows_agent", telemetria))
        if c.pc_agent_url:
            steps.append(("agent.py", lambda: self._agent(c.pc_agent_url, c.pc_agent_token)))
        if c.hub_url and c.hub_viewer_token:
            steps.append(("hub", lambda: self._hub(c.hub_pc_agent)))
        return {"nome": c.pc_name, **self._cached("pc", lambda: self._chain(c.pc_name, steps, c.pc_ip, (c.pc_ssh_port, 3389, 445)))}

    # ------------------------------------------------------------ Notebook
    def notebook_card(self) -> dict:
        c = self.cfg
        steps = []
        if c.notebook_agent_url:
            steps.append(("agent.py", lambda: self._agent(c.notebook_agent_url, c.notebook_agent_token)))
        if c.hub_url and c.hub_viewer_token:
            steps.append(("hub", lambda: self._hub(c.hub_notebook_agent)))
        return {"nome": c.notebook_name, **self._cached("nb", lambda: self._chain(c.notebook_name, steps, c.notebook_ip, (22, 443, 445)))}

    # ------------------------------------------------------------ testes (Admin)
    def test_hub(self) -> dict:
        c = self.cfg
        if not c.hub_url:
            return {"status": "unconfigured", "erro": "defina CC_HUB_URL (e CC_HUB_VIEWER_TOKEN para ler a frota)"}
        t0 = time.perf_counter()
        try:
            r = requests.get(c.hub_url + "/api/v1/health", timeout=8)          # no plano gratuito do Render a 1ª resposta demora
            r.raise_for_status()
        except requests.Timeout:
            return {"status": "error", "erro": "o hub não respondeu em 8 s (plano gratuito do Render dorme; tente de novo)"}
        except requests.RequestException as e:
            return {"status": "error", "erro": f"hub inacessível ({type(e).__name__})"}
        ms = round((time.perf_counter() - t0) * 1000)
        if not c.hub_viewer_token:
            return {"status": "ok", "latencia_ms": ms, "detalhe": "hub no ar; falta CC_HUB_VIEWER_TOKEN para ler a frota"}
        try:
            fleet = self.hub_fleet()
        except PermissionError as e:
            return {"status": "error", "latencia_ms": ms, "erro": str(e)}
        except (requests.RequestException, ValueError) as e:
            return {"status": "error", "latencia_ms": ms, "erro": f"frota ilegível ({type(e).__name__})"}
        ags = fleet.get("agents", [])
        return {"status": "ok", "latencia_ms": ms, "detalhe": f"{sum(1 for a in ags if a.get('status') != 'offline')}/{len(ags)} agentes online no hub"}

    def test_agent(self, which: str) -> dict:
        c = self.cfg
        url, tok = (c.pc_agent_url, c.pc_agent_token) if which == "pc" else (c.notebook_agent_url, c.notebook_agent_token)
        if not url:
            return {"status": "unconfigured", "erro": f"defina CC_{which.upper()}_AGENT_URL (e _TOKEN) para consultar o agent.py"}
        t0 = time.perf_counter()
        try:
            self._agent(url, tok)
        except PermissionError as e:
            return {"status": "error", "erro": str(e)}
        except requests.Timeout:
            return {"status": "error", "erro": f"{url} não respondeu em 2,5 s (agent.py parado ou máquina desligada)"}
        except (requests.RequestException, ValueError) as e:
            return {"status": "error", "erro": f"{url} inacessível ({type(e).__name__})"}
        return {"status": "ok", "latencia_ms": round((time.perf_counter() - t0) * 1000)}
