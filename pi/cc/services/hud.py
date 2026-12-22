"""Agregador do HUD: um único GET devolve SÓ fatos reais, módulo a módulo, com `estado` e `visivel`.

  estado: online | offline | unconfigured | error     visivel: online E não escondido no Admin
O front desenha no grid apenas os módulos `visivel`; o resto aparece (com o motivo real) só em Admin → Diagnóstico.
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import netutil, sysinfo

log = logging.getLogger("cc.services")
CFG_WAIT = "AGUARDANDO CONFIGURAÇÃO"
TTL_S = 3.0


def _mod(estado: str, dados=None, motivo=None, **extra) -> dict:
    return {"estado": estado, "dados": dados, "motivo": motivo, **extra}


def _from_service(st: dict, keep=("estado", "motivo")) -> dict:
    e = st.get("estado")
    if e == CFG_WAIT:
        return _mod("unconfigured", None, st.get("motivo") or "aguardando configuração")
    if e in ("ONLINE", "REPOUSO"):
        return _mod("online", st)
    return _mod("offline", None, st.get("motivo") or "sem resposta")


class Hud:
    def __init__(self, ctx):
        self.ctx = ctx
        self._lock = threading.Lock()
        self._cache = (0.0, None)

    # ------------------------------------------------------------ módulos
    def _pc(self):
        card = self.ctx.machines.pc_card()
        return self._machine(card)

    def _notebook(self):
        return self._machine(self.ctx.machines.notebook_card())

    @staticmethod
    def _machine(card: dict) -> dict:
        if card["estado"] == "online":
            return _mod("online", card.get("dados"), None, nome=card["nome"], origem=card["origem"], ms=card.get("ms"), obs=card.get("obs"))
        motivo = card.get("motivo") or "; ".join(f"{t['origem']}: {t['erro']}" for t in card.get("tentativas", []))
        return _mod(card["estado"], None, motivo, nome=card["nome"], tentativas=card.get("tentativas", []))

    def _presenca(self):
        return _mod("online", self.ctx.presence.status())

    def _luzes(self):
        st = self.ctx.lights.status()
        if st["estado"] == CFG_WAIT:
            return _mod("unconfigured", {"luzes": [], "problemas": st.get("problemas", [])}, st.get("motivo"))
        alive = [x for x in st["luzes"] if x["estado"] != "OFFLINE"]
        if not alive:
            return _mod("offline", st, "; ".join(f"{x['name']}: {x.get('motivo')}" for x in st["luzes"]))
        return _mod("online", st)

    def _rede(self):
        cfg = self.ctx.cfg
        info = netutil.net_info(cfg.gateway_override, cfg.lan_iface)
        gw = (info.get("gateway") or {}).get("ip")
        if gw:
            p = netutil.ping(gw)
            info["gateway"]["ping_ms"] = p["ms"]
            info["gateway"]["responde"] = p["ok"] if p["disponivel"] else None
        if not info["lan"]:
            return _mod("error", info, "não encontrei interface de rede ativa na Pi")
        try:
            sec = self.ctx.security.list(1)["nao_reconhecidos"]
        except Exception:                                                # noqa: BLE001
            sec = None
        return _mod("online", {**info, "alertas_seguranca": sec})

    def _impressora(self):
        st = self.ctx.printer.status()
        if st.get("estado") == "ONLINE" and not st.get("conectada"):
            return _mod("offline", None, f"OctoPrint no ar, impressora desconectada ({st.get('octoprint_estado')})")
        return _from_service(st)

    def _pihole(self):
        return _from_service(self.ctx.pihole.status())

    def _perifericos(self):
        snap = self.ctx.peripherals.snapshot()
        if snap["itens"]:
            return _mod("online", snap)
        if not snap["fontes_configuradas"]:
            return _mod("unconfigured", snap, "nenhuma fonte de periféricos configurada")
        return _mod("offline", snap, "; ".join(f"{k}: {v}" for k, v in snap["erros"].items()) or "nenhum periférico com sinal")

    def _pi(self):
        return _mod("online", sysinfo.status())

    def _clima(self):
        w = self.ctx.weather.get()
        return _mod("online", w) if w.get("ok") else _mod("offline", None, w.get("erro"))

    # ------------------------------------------------------------ alertas (limites do Admin)
    def _alertas(self, mods: dict) -> list:
        c, out = self.ctx.cfg, []

        def add(nivel, msg):
            out.append({"nivel": nivel, "msg": msg})
        for key in ("pc", "notebook"):
            m = mods.get(key)
            d = (m or {}).get("dados") if m and m["estado"] == "online" else None
            if not d:
                continue
            nome = m["nome"]
            t = (d.get("cpu") or {}).get("temp_c")
            if t is not None and t >= c.alert_cpu_temp:
                add("crit", f"{nome}: CPU a {t:.0f} °C (limite {c.alert_cpu_temp})")
            g = (d.get("gpu") or {}).get("temp_c")
            if g is not None and g >= c.alert_gpu_temp:
                add("crit", f"{nome}: GPU a {g:.0f} °C (limite {c.alert_gpu_temp})")
            r = (d.get("ram") or {}).get("percent")
            if r is not None and r >= c.alert_ram:
                add("warn", f"{nome}: RAM em {r:.0f}% (limite {c.alert_ram}%)")
            k = (d.get("disco") or {}).get("percent")
            if k is not None and k >= c.alert_disk:
                add("warn", f"{nome}: disco em {k:.0f}% (limite {c.alert_disk}%)")
            b = d.get("bateria")
            if b and b.get("percent") is not None and b["percent"] <= 15 and not b.get("carregando"):
                add("warn", f"{nome}: bateria em {b['percent']:.0f}%")
        pi = mods.get("pi", {}).get("dados") or {}
        if pi.get("temp_c") is not None and pi["temp_c"] >= c.alert_pi_temp:
            add("crit", f"Raspberry Pi a {pi['temp_c']:.0f} °C (limite {c.alert_pi_temp})")
        for a in pi.get("alertas", []):
            add("crit" if a["nivel"] == "crit" else "warn", f"Pi: {a['msg']}")
        sec = (mods.get("rede", {}).get("dados") or {}).get("alertas_seguranca")
        if sec:
            add("crit", f"{sec} alerta(s) de segurança não reconhecido(s)")
        for it in (mods.get("perifericos", {}).get("dados") or {}).get("itens", []):
            if it.get("bateria") is not None and it["bateria"] <= 20 and not it.get("carregando"):
                add("warn", f"{it['nome']}: bateria em {it['bateria']}%")
        return out

    # ------------------------------------------------------------ montagem
    def build(self, force: bool = False) -> dict:
        with self._lock:
            ts, val = self._cache
            if val and not force and time.time() - ts < TTL_S:
                return val
        jobs = {"pc": self._pc, "notebook": self._notebook, "presenca": self._presenca, "luzes": self._luzes, "rede": self._rede,
                "impressora": self._impressora, "pihole": self._pihole, "perifericos": self._perifericos, "pi": self._pi, "clima": self._clima}

        def run(item):
            k, fn = item
            try:
                return k, fn()
            except Exception as e:                                       # noqa: BLE001  (um módulo quebrado não derruba o HUD)
                log.exception("módulo '%s' falhou", k)
                return k, _mod("error", None, f"erro interno: {type(e).__name__}")
        with ThreadPoolExecutor(max_workers=8) as ex:
            mods = dict(ex.map(run, jobs.items()))
        off = self.ctx.cfg.modules_off
        for k, m in mods.items():
            m["escondido"] = k in off
            m["visivel"] = m["estado"] == "online" and k not in off
        cfg = self.ctx.cfg
        val = {"ok": True, "ts": time.time(), "tema_padrao": cfg.theme_default, "modulos": mods, "alertas": self._alertas(mods),
               "nomes": {"pc": cfg.pc_name, "notebook": cfg.notebook_name, "impressora": cfg.printer_name}, "cidade": cfg.city,
               "limites": {"cpu_temp": cfg.alert_cpu_temp, "gpu_temp": cfg.alert_gpu_temp, "ram": cfg.alert_ram, "disco": cfg.alert_disk, "pi_temp": cfg.alert_pi_temp}}
        with self._lock:
            self._cache = (time.time(), val)
        return val

    def invalidate(self) -> None:
        with self._lock:
            self._cache = (0.0, None)
