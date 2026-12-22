"""HUD agregado, rede real, periféricos, e Admin (configurações, diagnóstico, logs). Tudo exige o token `api`, exceto o
relato de periféricos (que também aceita os tokens `hook` e `pc`, para coletores)."""
from flask import Blueprint, jsonify, request

from ..ctx import get_ctx
from ..services import diagnostics, events, netutil
from ..services.peripherals import PeriphError
from ..services.settings import SettingsError
from . import body

bp = Blueprint("admin", __name__)


@bp.get("/api/hud")
def hud():
    return jsonify(get_ctx().hud.build(force=request.args.get("fresh") == "1"))


@bp.get("/api/network/info")
def network_info():
    c = get_ctx().cfg
    info = netutil.net_info(c.gateway_override, c.lan_iface)
    return jsonify({"ok": bool(info["lan"]), **info, **({} if info["lan"] else {"erro": "nenhuma interface de rede ativa"})})


# ---- periféricos (só com fonte real)
@bp.get("/api/peripherals")
def peripherals():
    return jsonify({"ok": True, **get_ctx().peripherals.snapshot()})


@bp.post("/api/peripherals/report")
def peripherals_report():
    try:
        n = get_ctx().peripherals.report(request.get_json(silent=True))
    except PeriphError as e:
        return jsonify({"ok": False, "erro": str(e)}), 400
    get_ctx().hud.invalidate()
    return jsonify({"ok": True, "aceitos": n})


# ---- configurações seguras
@bp.get("/api/admin/settings")
def settings_get():
    s = get_ctx().settings
    return jsonify({"ok": True, "valores": s.get(), "limites": s.meta()})


@bp.put("/api/admin/settings")
def settings_put():
    try:
        vals = get_ctx().settings.apply(body())
    except SettingsError as e:
        return jsonify({"ok": False, "erro": str(e)}), 400
    return jsonify({"ok": True, "valores": vals})


@bp.post("/api/admin/settings/reset")
def settings_reset():
    return jsonify({"ok": True, "valores": get_ctx().settings.reset()})


# ---- diagnóstico
@bp.get("/api/admin/diagnostics")
def diag_all():
    c = get_ctx()
    return jsonify({"ok": True, "modulos": c.diag.run_all(), "avisos": c.diag.config_warnings()})


@bp.post("/api/admin/test/<mod>")
def diag_one(mod):
    if mod not in diagnostics.IDS:
        return jsonify({"ok": False, "erro": f"módulo desconhecido; use: {', '.join(diagnostics.IDS)}"}), 404
    r = get_ctx().diag.run(mod, speak=body().get("speak") is True)
    return jsonify({"ok": r["status"] == "ok", **r})


# ---- logs reais
@bp.get("/api/admin/logs")
def logs_get():
    filtro = request.args.get("filtro", "todos")
    if filtro not in events.FILTROS:
        return jsonify({"ok": False, "erro": f"filtro deve ser um de: {', '.join(events.FILTROS)}"}), 400
    try:
        limite = int(request.args.get("limite", 50))
    except ValueError:
        return jsonify({"ok": False, "erro": "limite deve ser inteiro"}), 400
    return jsonify({"ok": True, "filtro": filtro, "eventos": get_ctx().events.list(filtro, limite)})


@bp.delete("/api/admin/logs")
def logs_clear():
    return jsonify({"ok": True, "removidos": get_ctx().events.clear()})
