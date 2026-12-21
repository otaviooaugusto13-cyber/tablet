"""Proxy autenticado e RESTRITO para o OctoPrint local (Elegoo Neptune 3 por USB). Só comandos fixos."""
from __future__ import annotations

import requests

CFG_WAIT = "AGUARDANDO CONFIGURAÇÃO"
COMMANDS = ("preheat_pla", "cooldown", "home", "pause", "resume", "cancel")
NEEDS_CONFIRM = {"cancel"}
IDLE_ONLY = {"preheat_pla", "cooldown", "home"}          # mexer em temperatura/eixos durante a impressão estraga a peça


class Printer:
    def __init__(self, cfg):
        self.cfg = cfg
        self.s = requests.Session()
        self.s.headers["X-Api-Key"] = cfg.octo_key

    def _get(self, path: str):
        return self.s.get(self.cfg.octo_url + path, timeout=4)

    def _post(self, path: str, body: dict):
        return self.s.post(self.cfg.octo_url + path, json=body, timeout=6)

    def status(self) -> dict:
        c = self.cfg
        base = {"nome": c.printer_name}
        if not c.octo_key:
            return {**base, "estado": CFG_WAIT, "motivo": "defina CC_OCTOPRINT_API_KEY"}
        try:
            conn = self._get("/api/connection")
            if conn.status_code in (401, 403):
                return {**base, "estado": "OFFLINE", "motivo": "OctoPrint recusou a API key"}
            conn.raise_for_status()
            cstate = (conn.json().get("current") or {}).get("state") or "Desconhecido"
        except (requests.RequestException, ValueError) as e:
            return {**base, "estado": "OFFLINE", "motivo": f"OctoPrint inacessível em {c.octo_url} ({type(e).__name__})"}

        res = {**base, "estado": "ONLINE", "octoprint_estado": cstate, "conectada": not cstate.lower().startswith(("closed", "offline", "detecting")),
               "imprimindo": False, "pausada": False, "progresso": None, "restante_s": None, "arquivo": None,
               "bico": None, "mesa": None}
        try:
            job = self._get("/api/job").json()
            prog = job.get("progress") or {}
            res["arquivo"] = ((job.get("job") or {}).get("file") or {}).get("name")
            if prog.get("completion") is not None:
                res["progresso"] = round(float(prog["completion"]), 1)
            res["restante_s"] = prog.get("printTimeLeft")
            res["decorrido_s"] = prog.get("printTime")
            st = job.get("state") or ""
            res["imprimindo"] = st.lower().startswith("print")
            res["pausada"] = st.lower().startswith("paus")
        except (requests.RequestException, ValueError):
            pass
        if res["conectada"]:
            try:
                p = self._get("/api/printer")
                if p.status_code == 200:
                    j = p.json()
                    t = j.get("temperature") or {}
                    for dst, src in (("bico", "tool0"), ("mesa", "bed")):
                        if src in t:
                            res[dst] = {"atual": t[src].get("actual"), "alvo": t[src].get("target")}
                    fl = (j.get("state") or {}).get("flags") or {}
                    res["imprimindo"] = bool(fl.get("printing")) or res["imprimindo"]
                    res["pausada"] = bool(fl.get("paused") or fl.get("pausing")) or res["pausada"]
            except (requests.RequestException, ValueError):
                pass
        return res

    def command(self, cmd: str, confirm: bool = False) -> dict:
        c = self.cfg
        if cmd not in COMMANDS:
            return {"ok": False, "detalhe": "comando não permitido"}
        if cmd in NEEDS_CONFIRM and confirm is not True:
            return {"ok": False, "precisa_confirmar": True, "detalhe": "confirmação necessária"}
        if not c.octo_key:
            return {"ok": False, "estado": CFG_WAIT, "detalhe": "defina CC_OCTOPRINT_API_KEY"}
        st = self.status()
        if st.get("estado") != "ONLINE" or not st.get("conectada"):
            return {"ok": False, "detalhe": "impressora não está conectada ao OctoPrint"}
        busy = st["imprimindo"] or st["pausada"]
        if cmd in IDLE_ONLY and busy:
            return {"ok": False, "detalhe": "bloqueado: há uma impressão em andamento"}
        if cmd in ("pause", "resume", "cancel") and not busy:
            return {"ok": False, "detalhe": "não há impressão em andamento"}
        try:
            if cmd == "preheat_pla":
                a = self._post("/api/printer/tool", {"command": "target", "targets": {"tool0": c.pla_nozzle}})
                b = self._post("/api/printer/bed", {"command": "target", "target": c.pla_bed})
                resp = a if not a.ok else b
                msg = f"pré-aquecendo PLA: bico {c.pla_nozzle} °C, mesa {c.pla_bed} °C"
            elif cmd == "cooldown":
                a = self._post("/api/printer/tool", {"command": "target", "targets": {"tool0": 0}})
                b = self._post("/api/printer/bed", {"command": "target", "target": 0})
                resp, msg = (a if not a.ok else b), "aquecimento desligado"
            elif cmd == "home":
                resp, msg = self._post("/api/printer/printhead", {"command": "home", "axes": ["x", "y", "z"]}), "homing X/Y/Z"
            elif cmd == "pause":
                resp, msg = self._post("/api/job", {"command": "pause", "action": "pause"}), "impressão pausada"
            elif cmd == "resume":
                resp, msg = self._post("/api/job", {"command": "pause", "action": "resume"}), "impressão retomada"
            else:
                resp, msg = self._post("/api/job", {"command": "cancel"}), "impressão cancelada"
        except requests.RequestException as e:
            return {"ok": False, "detalhe": f"OctoPrint inacessível ({type(e).__name__})"}
        if resp.ok:
            return {"ok": True, "detalhe": msg}
        return {"ok": False, "detalhe": f"OctoPrint respondeu HTTP {resp.status_code}"}
