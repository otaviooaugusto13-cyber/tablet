from flask import Blueprint, jsonify

from ..ctx import get_ctx
from ..services import routines
from . import body

bp = Blueprint("routines", __name__)


@bp.post("/rotina/bom-dia")
def bom_dia():
    return jsonify(routines.rotina_bom_dia(get_ctx()))


@bp.post("/rotina/cheguei")
def cheguei():
    get_ctx().presence.mark_home()
    res = routines.rotina_cheguei(get_ctx())
    get_ctx().presence.record(res)
    return jsonify(res)


@bp.post("/api/protocolos/<nome>")
def protocolo(nome):
    fn = routines.PROTOCOLS.get(nome)
    if not fn:
        return jsonify({"ok": False, "erro": "protocolo desconhecido", "validos": list(routines.PROTOCOLS)}), 404
    if nome in routines.NEEDS_CONFIRM and body().get("confirm") is not True:
        return jsonify({"ok": False, "precisa_confirmar": True, "erro": "envie {\"confirm\": true}"}), 400
    res = fn(get_ctx())
    return jsonify({"ok": all(p["ok"] or p.get("pulado") for p in res["passos"]), **res})
