from flask import Blueprint, jsonify

from ..ctx import get_ctx
from . import body

bp = Blueprint("security", __name__)


@bp.get("/api/security/alerts")
def alerts():
    c = get_ctx()
    hp = c.honeypot.info() if c.honeypot else {"ativo": False, "portas": [], "falhas": {}}
    return jsonify({"ok": True, **c.security.list(), "honeypot": hp, "habilitado": c.cfg.honeypot_on})


@bp.post("/api/security/alerts/ack")
def ack():
    which = body().get("id", "all")
    if which != "all" and (isinstance(which, bool) or not isinstance(which, int)):
        return jsonify({"ok": False, "erro": "id deve ser número ou 'all'"}), 400
    return jsonify({"ok": True, "reconhecidos": get_ctx().security.ack(which)})
