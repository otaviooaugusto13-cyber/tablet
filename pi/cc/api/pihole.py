from flask import Blueprint, jsonify

from ..ctx import get_ctx
from . import reply

bp = Blueprint("pihole", __name__)


@bp.get("/api/pihole/status")
def status():
    return jsonify({"ok": True, **get_ctx().pihole.status()})


@bp.post("/api/pihole/pause")
def pause():
    return reply(get_ctx().pihole.pause(300), fail_status=502)         # fixo: 300 s


@bp.post("/api/pihole/resume")
def resume():
    return reply(get_ctx().pihole.resume(), fail_status=502)


@bp.get("/api/pihole/tail")
def tail():
    return jsonify({"ok": True, **get_ctx().pihole.blocked_tail(25)})
