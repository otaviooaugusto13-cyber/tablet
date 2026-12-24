"""Rotas que o painel principal (web/index.html + js/api.js) chama quando a "URL da API" é o hub.

O hub só conhece o que os agentes enviam por heartbeat. Por isso aqui só há dados reais (PC e Notebook);
o que depende da Raspberry Pi (luzes, presença, rotinas, rede, Admin) volta como não configurado.
"""
from __future__ import annotations

from flask import Flask, jsonify

# id do agente em CC_AGENTS -> card do painel
CARDS = {"pc-principal": "pc", "notebook": "notebook", "raspberry": "pi"}   # "raspberry" só aparece se estiver em CC_AGENTS
SEM_LUZES = "o hub não controla luzes; isso exige a API da Raspberry Pi"


def _module(agent: dict) -> dict:
    status, m = agent["status"], agent["metrics"]
    base = {"nome": agent["name"], "origem": "hub", "escondido": False, "visivel": True,
            "dados": None, "motivo": None, "ultimo_s": agent["age_s"]}
    if status in ("online", "degraded") and m:
        dados = {"cpu": {"percent": m["cpu"]}, "ram": {"percent": m["ram"]}, "disco": {"percent": m["disk"]},
                 "uptime_s": m["uptime_s"], "host": (agent["host"] or {}).get("hostname")}
        return {**base, "estado": "online", "dados": dados}
    motivo = "; ".join(r["msg"] for r in agent["reasons"]) or "sem dados"
    return {**base, "estado": "unconfigured" if status == "pending" else "offline", "motivo": motivo}


def build_hud(snapshot: dict, cfg) -> dict:
    mods, alerts = {}, []
    for a in snapshot["agents"]:
        card = CARDS.get(a["id"])
        if card:
            mods[card] = _module(a)
        alerts += [{"nivel": r["sev"], "msg": f"{a['name']}: {r['msg']}"}
                   for r in a["reasons"] if r["sev"] in ("warn", "crit")]
    return {"ok": True, "modo": "hub", "ts": snapshot["server_ts"], "tema_padrao": "dark", "modulos": mods,
            "alertas": alerts, "limites": {"ram": cfg.ram_warn, "disco": cfg.disk_warn}}


def register_panel(app: Flask, cfg, fleet, viewer_gate) -> None:
    @app.get("/api/health")
    def panel_health():
        return jsonify({"ok": True, "modo": "hub"})

    @app.get("/api/pi/status")          # o painel usa esta rota para conferir o token no login
    def panel_status():
        return viewer_gate() or jsonify({"ok": True, "modo": "hub"})

    @app.get("/api/hud")
    def panel_hud():
        return viewer_gate() or jsonify(build_hud(fleet.snapshot(), cfg))

    @app.get("/api/config")
    def panel_config():
        return viewer_gate() or jsonify({"ok": True, "modo": "hub", "recursos": {}})

    @app.get("/api/lights")
    def panel_lights():
        return viewer_gate() or jsonify({"ok": True, "estado": "NAO_CONFIGURADO", "luzes": [], "motivo": SEM_LUZES})
