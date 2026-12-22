"""Testes REAIS de cada módulo para o Admin. Formato único: {id, nome, status: ok|error|unconfigured, latencia_ms, erro, detalhe}.

Nada aqui aciona aparelhos (exceto o teste de voz, que só roda se o usuário pedir `speak`): são leituras e pings."""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor

from . import netutil

log = logging.getLogger("cc.services")
CFG_WAIT = "AGUARDANDO CONFIGURAÇÃO"

MODULOS = [("pc", "PC principal"), ("notebook", "Notebook"), ("luzes", "Luzes (Smart Life / Tuya / SmartThings / HTTP)"),
           ("porta", "Sensor de porta"), ("celular", "Ping do celular"), ("voicemonkey", "Voice Monkey (Alexa)"),
           ("hub", "Hub de telemetria"), ("pihole", "Pi-hole"), ("impressora", "Impressora 3D (OctoPrint)"),
           ("perifericos", "Periféricos"), ("obs", "OBS"), ("tablet_adb", "Tela do tablet (ADB)"), ("ps5", "PlayStation 5"),
           ("switch", "Nintendo Switch")]
IDS = [m for m, _n in MODULOS]


def _wrap(mod_id: str, nome: str, fn) -> dict:
    t0 = time.perf_counter()
    try:
        r = fn()
    except Exception as e:                                               # noqa: BLE001  (um teste nunca derruba os outros)
        log.exception("teste '%s' falhou por exceção", mod_id)
        r = {"status": "error", "erro": f"exceção interna: {type(e).__name__}"}
    r.setdefault("latencia_ms", None)
    r.setdefault("erro", None)
    r["id"], r["nome"], r["ts"] = mod_id, nome, time.time()
    if r["latencia_ms"] is None and r["status"] == "ok":
        r["latencia_ms"] = round((time.perf_counter() - t0) * 1000)
    if r["status"] == "error":
        log.warning("teste '%s': %s", mod_id, r["erro"])
    return r


def _from_state(st: dict, ok_detail: str = "") -> dict:
    """Converte o `estado` dos serviços (ONLINE/OFFLINE/AGUARDANDO CONFIGURAÇÃO) para ok/error/unconfigured."""
    e = st.get("estado")
    if e == CFG_WAIT:
        return {"status": "unconfigured", "erro": st.get("motivo") or "aguardando configuração"}
    if e in ("ONLINE", "REPOUSO"):
        return {"status": "ok", "detalhe": ok_detail or (e.lower() if e == "REPOUSO" else ""), "latencia_ms": st.get("ms")}
    return {"status": "error", "erro": st.get("motivo") or "sem resposta"}


class Diagnostics:
    def __init__(self, ctx):
        self.ctx = ctx

    def _t(self, mod_id: str, speak: bool = False) -> dict:
        c = self.ctx
        cfg = c.cfg
        if mod_id == "pc":
            card = c.machines.pc_card()
            if card["estado"] == "online":
                return {"status": "ok", "detalhe": f"origem: {card['origem']}", "latencia_ms": card.get("ms")}
            return {"status": "unconfigured" if card["estado"] == "unconfigured" else "error",
                    "erro": "; ".join(f"{t['origem']}: {t['erro']}" for t in card["tentativas"]) or card.get("motivo")}
        if mod_id == "notebook":
            card = c.machines.notebook_card()
            if card["estado"] == "online":
                return {"status": "ok", "detalhe": f"origem: {card['origem']}", "latencia_ms": card.get("ms")}
            return {"status": "unconfigured" if card["estado"] == "unconfigured" else "error",
                    "erro": "; ".join(f"{t['origem']}: {t['erro']}" for t in card["tentativas"]) or card.get("motivo")}
        if mod_id == "luzes":
            return c.lights.test()
        if mod_id == "porta":
            if not cfg.use_door_sensor:
                return {"status": "unconfigured", "erro": "USE_DOOR_SENSOR=false (sensor desativado no .env)"}
            last = c.presence.status().get("porta_ultimo_pulso")
            if not last:
                return {"status": "error", "erro": "nenhum pulso recebido ainda (o Echo/fauxmo da 'porta do quarto' nunca chamou /api/presence/door)"}
            return {"status": "ok", "detalhe": f"último pulso há {round(time.time() - last)} s"}
        if mod_id == "celular":
            if not cfg.phone_local_ip:
                return {"status": "unconfigured", "erro": "defina PHONE_LOCAL_IP (IP fixo do celular na LAN)"}
            info = netutil.net_info(cfg.gateway_override, cfg.lan_iface)
            warn = None
            if netutil.ip_in_lan(cfg.phone_local_ip, info) is False:
                fix = netutil.suggest_ip(cfg.phone_local_ip, info)
                warn = f"{cfg.phone_local_ip} NÃO está na sua rede {info['lan']['cidr']}" + (f" — você quis dizer {fix}?" if fix else "")
            p = netutil.ping(cfg.phone_local_ip)
            if not p["disponivel"]:
                return {"status": "error", "erro": "o comando 'ping' não existe nesta máquina"}
            if p["ok"]:
                return {"status": "ok", "latencia_ms": p["ms"], "detalhe": "responde a ping" + (f" · ATENÇÃO: {warn}" if warn else "")}
            code, out = netutil.run(["ip", "neigh", "show", cfg.phone_local_ip], timeout=3)
            estado = next((s for s in ("REACHABLE", "DELAY", "STALE") if s in out), None)
            return {"status": "error", "erro": (warn + ". " if warn else "") + f"sem resposta a ping (o celular em repouso profundo costuma ignorar ping)"
                    + (f"; tabela ARP: {estado}" if estado else "; ausente da tabela ARP")}
        if mod_id == "voicemonkey":
            return c.alexa.test(speak)
        if mod_id == "hub":
            return c.machines.test_hub()
        if mod_id == "pihole":
            return _from_state(c.pihole.status(), "bloqueio ativo")
        if mod_id == "impressora":
            st = c.printer.status()
            if st.get("estado") == "ONLINE" and not st.get("conectada"):
                return {"status": "error", "erro": f"OctoPrint no ar, mas a impressora não está conectada (estado: {st.get('octoprint_estado')})"}
            return _from_state(st)
        if mod_id == "perifericos":
            return c.peripherals.test()
        if mod_id == "obs":
            if not c.obs.configured:
                return {"status": "unconfigured", "erro": "defina CC_OBS_PASSWORD (e CC_OBS_HOST/CC_PC_IP)"}
            if c.pc.status().get("estado") != "ONLINE":
                return {"status": "error", "erro": "o PC está desligado: o OBS roda nele"}
            return _from_state(c.obs.status())
        if mod_id == "tablet_adb":
            if not cfg.adb_target:
                return {"status": "unconfigured", "erro": "defina CC_ADB_TARGET (ip:porta do ADB sem fio)"}
            ok, out = c.tablet._connect()
            return {"status": "ok"} if ok else {"status": "error", "erro": f"ADB não conectou: {out[:160] or 'sem resposta'}"}
        if mod_id in ("ps5", "switch"):
            d = c.devices.status()[mod_id]
            return _from_state(d, d.get("metodo") or "")
        return {"status": "error", "erro": "módulo desconhecido"}

    def run(self, mod_id: str, speak: bool = False) -> dict:
        nome = dict(MODULOS).get(mod_id)
        if nome is None:
            return {"id": mod_id, "status": "error", "erro": "módulo desconhecido", "nome": mod_id, "latencia_ms": None, "ts": time.time()}
        return _wrap(mod_id, nome, lambda: self._t(mod_id, speak))

    def run_all(self) -> list:
        with ThreadPoolExecutor(max_workers=6) as ex:
            return list(ex.map(self.run, IDS))

    def config_warnings(self) -> list:
        """IPs configurados que NÃO estão na sub-rede real (ex.: 192.68.3.19 digitado no lugar de 192.168.3.19)."""
        cfg = self.ctx.cfg
        info = netutil.net_info(cfg.gateway_override, cfg.lan_iface)
        if not info["lan"]:
            return []
        out = []
        adb_host = cfg.adb_target.rsplit(":", 1)[0] if cfg.adb_target else ""
        for var, val in (("CC_PC_IP", cfg.pc_ip), ("PHONE_LOCAL_IP", cfg.phone_local_ip), ("CC_NOTEBOOK_IP", cfg.notebook_ip),
                         ("CC_PS5_IP", cfg.ps5_ip), ("CC_SWITCH_IP", cfg.switch_ip), ("CC_ADB_TARGET", adb_host)):
            if val and netutil.ip_in_lan(val, info) is False:
                fix = netutil.suggest_ip(val, info)
                out.append({"variavel": var, "valor": val, "rede": info["lan"]["cidr"],
                            "mensagem": f"{var}={val} está fora da sua rede {info['lan']['cidr']}" + (f" — você quis dizer {fix}?" if fix else "")})
        for m in self.ctx.lights.load():
            if m.get("ip") and netutil.ip_in_lan(m["ip"], info) is False:
                fix = netutil.suggest_ip(m["ip"], info)
                out.append({"variavel": f"lights.json · {m['name']}", "valor": m["ip"], "rede": info["lan"]["cidr"],
                            "mensagem": f"IP da luz '{m['name']}' ({m['ip']}) está fora da sua rede {info['lan']['cidr']}" + (f" — você quis dizer {fix}?" if fix else "")})
        return out
