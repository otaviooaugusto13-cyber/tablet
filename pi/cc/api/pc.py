from flask import Blueprint, jsonify, request

from ..ctx import get_ctx
from . import body, reply

bp = Blueprint("pc", __name__)
MAX_TELEMETRY = 8192


@bp.post("/api/pc/telemetry")
def post_telemetry():
    if (request.content_length or 0) > MAX_TELEMETRY:
        return jsonify({"ok": False, "erro": "payload grande demais"}), 413
    try:
        get_ctx().pc.ingest(request.get_json(silent=True))
    except ValueError as e:
        return jsonify({"ok": False, "erro": str(e)}), 400
    return jsonify({"ok": True})


@bp.get("/api/pc/telemetry")
def get_telemetry():
    return jsonify({"ok": True, **get_ctx().pc.telemetry()})


@bp.post("/api/pc/wake")
def wake():
    return reply(get_ctx().pc.wake(), fail_status=503)


@bp.post("/api/pc/shutdown")
def shutdown():
    if body().get("confirm") is not True:                      # confirmação exigida NO SERVIDOR, não só no modal do front
        return jsonify({"ok": False, "precisa_confirmar": True, "erro": "envie {\"confirm\": true}"}), 400
    return reply(get_ctx().pc.shutdown(), fail_status=502)
