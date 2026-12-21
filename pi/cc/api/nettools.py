from flask import Blueprint, jsonify

from ..ctx import get_ctx
from ..services import nettools
from . import body

bp = Blueprint("nettools", __name__)


@bp.post("/api/nettools/run")
def run():
    b = body()
    res = nettools.run_tool(str(b.get("ferramenta", "")), str(b.get("alvo", "")), b.get("portas"))
    if "erro" in res:                                           # entrada inválida/recusada: 400 (ou 429 se ocupada)
        return jsonify(res), (429 if "ocupada" in res["erro"] else 400)
    return jsonify(res)


@bp.get("/api/nettools/games")
def games():
    return jsonify({"ok": True, "nota": "latência TCP até o serviço (não até o servidor da partida)",
                    "itens": nettools.game_latency(get_ctx().cfg.game_targets)})


@bp.post("/api/nettools/scan")
def scan():
    res = get_ctx().scan_lan()
    return jsonify(res), (200 if res.get("ok") else 409)
