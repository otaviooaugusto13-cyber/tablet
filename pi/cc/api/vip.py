from flask import Blueprint, jsonify

from ..ctx import get_ctx
from . import body

bp = Blueprint("vip", __name__)


@bp.get("/api/vip")
def list_vip():
    v = get_ctx().vip
    return jsonify({"ok": True, "vips": v.list(), "pendentes": v.pending()})


@bp.post("/api/vip")
def add_vip():
    r = get_ctx().vip.add(str(body().get("nome", "")))
    return jsonify(r), (201 if r["ok"] else 400)


@bp.delete("/api/vip/<int:vid>")
def del_vip(vid):
    ok = get_ctx().vip.remove(vid)
    return jsonify({"ok": ok}), (200 if ok else 404)


@bp.post("/api/notificacao")
def notificacao():
    """MacroDroid → só o NOME do remetente. Aceita {"remetente": "..."} (ou sender/nome). Texto de mensagem nunca é lido."""
    b = body()
    sender = b.get("remetente") or b.get("sender") or b.get("nome") or ""
    r = get_ctx().vip.notify(str(sender))
    return jsonify(r), (200 if r["ok"] else 400)


@bp.post("/api/notificacao/clear")
def notificacao_clear():
    b = body()
    n = get_ctx().vip.clear(str(b.get("remetente") or b.get("sender") or b.get("nome") or ""))
    return jsonify({"ok": True, "removidas": n})
