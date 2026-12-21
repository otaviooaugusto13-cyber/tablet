import time

from flask import Blueprint, jsonify

from ..ctx import get_ctx
from . import body, reply

bp = Blueprint("devices", __name__)
CFG_WAIT = "AGUARDANDO CONFIGURAÇÃO"


@bp.get("/api/devices/status")
def devices_status():
    c = get_ctx()
    pc = c.pc.status()
    if not c.obs.configured:
        obs = {"estado": CFG_WAIT, "motivo": "defina CC_OBS_PASSWORD"}
    elif pc["estado"] != "ONLINE":
        obs = {"estado": "STANDBY", "motivo": "PC desligado"}
    else:
        obs = c.obs.status()
    return jsonify({"ok": True, "ts": time.time(), "pc": pc, **c.devices.status(), "obs": obs,
                    "tablet": {"estado": "CONFIGURADO" if c.cfg.adb_target else CFG_WAIT}})


@bp.post("/api/ps5/wake")
def ps5_wake():
    return reply(get_ctx().devices.ps5_wake(), fail_status=502)


# ---- luzes (Tuya local)
@bp.get("/api/lights")
def lights():
    return jsonify({"ok": True, **get_ctx().lights.status()})


@bp.post("/api/lights/toggle")
def lights_toggle():
    b = body()
    on = b.get("on")
    return reply(get_ctx().lights.toggle(b.get("id", "all"), on if isinstance(on, bool) else None), fail_status=502)


@bp.post("/api/lights/set")
def lights_set():
    b = body()
    return reply(get_ctx().lights.set_brightness(str(b.get("id", "")), b.get("brilho")), fail_status=502)


# ---- OBS
@bp.post("/api/obs/scene")
def obs_scene():
    return reply(get_ctx().obs.set_scene(str(body().get("cena", ""))), fail_status=502)


@bp.post("/api/obs/mute")
def obs_mute():
    m = body().get("mudo")
    return reply(get_ctx().obs.set_mute(m if isinstance(m, bool) else None), fail_status=502)


# ---- tela do tablet (ADB)
@bp.post("/api/tablet/tela")
def tablet_screen():
    return reply(get_ctx().tablet.screen(str(body().get("acao", ""))), fail_status=502)
