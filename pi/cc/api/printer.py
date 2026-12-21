from flask import Blueprint, jsonify

from ..ctx import get_ctx
from . import body, reply

bp = Blueprint("printer", __name__)


@bp.get("/api/octoprint/status")
def status():
    return jsonify({"ok": True, **get_ctx().printer.status()})


@bp.post("/api/octoprint/command")
def command():
    b = body()
    res = get_ctx().printer.command(str(b.get("cmd", "")), b.get("confirm") is True)
    if res.get("precisa_confirmar"):
        return jsonify(res), 400
    return reply(res, fail_status=409)
