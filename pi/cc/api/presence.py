from flask import Blueprint, Response, jsonify, request

from ..ctx import get_ctx

bp = Blueprint("presence", __name__)


def _data() -> dict:
    j = request.get_json(force=True, silent=True)      # tolera webhooks sem Content-Type
    return j if isinstance(j, dict) else {}


@bp.post("/api/presence/wifi")
def wifi():
    status = _data().get("status")
    if status not in ("connected", "disconnected"):
        return jsonify({"ok": False, "erro": "status deve ser connected ou disconnected"}), 400
    return jsonify(get_ctx().presence.wifi(status))


@bp.post("/api/presence/door")
def door():
    event = _data().get("event")
    if event == "close":                                # o fauxmo exige um comando "desligar"
        return jsonify({"ok": True, "acao": "ignorado"})
    if event != "open":
        return jsonify({"ok": False, "erro": "event deve ser open"}), 400
    return jsonify(get_ctx().presence.door())


@bp.get("/api/presence/status")
def status():
    return jsonify(get_ctx().presence.status())


@bp.post("/api/presence/reset")
def reset():
    return jsonify(get_ctx().presence.reset())


@bp.post("/api/presence/away")
def away():
    return jsonify(get_ctx().presence.away())


@bp.post("/api/presence/test")
def test_arrival():
    return jsonify(get_ctx().presence.test_arrival())


@bp.get("/api/presence/door-state")
def door_state():                                   # fauxmo consulta aqui: o sensor está sempre "desligado"
    return Response("off", mimetype="text/plain")
