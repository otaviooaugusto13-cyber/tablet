import time

from flask import Blueprint, jsonify

from ..ctx import get_ctx
from ..services import sysinfo

bp = Blueprint("system", __name__)


@bp.get("/api/health")
def health():
    return jsonify({"ok": True, "servico": "command-center-pi", "ts": time.time()})


@bp.get("/api/config")
def config():
    c = get_ctx().cfg
    return jsonify({"ok": True, "cidade": c.city, "tz": c.tz, "recursos": c.features(),
                    "cameras": c.cameras, "jogos": [t["name"] for t in c.game_targets],
                    "impressora": c.printer_name, "isca": c.honeypot_ports if c.honeypot_on else []})


@bp.get("/api/pi/status")
def pi_status():
    return jsonify({"ok": True, **sysinfo.status()})
