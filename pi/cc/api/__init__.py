"""Blueprints REST. Cada módulo cuida de uma área; a lógica real fica em cc/services."""
from flask import Flask, jsonify, request


def body() -> dict:
    j = request.get_json(silent=True)
    return j if isinstance(j, dict) else {}


def reply(res: dict, ok_status: int = 200, fail_status: int = 200):
    """Respostas de ação: HTTP 200 mesmo quando a ação falha por causa do mundo real (PC desligado etc.);
    o campo `ok` diz o que aconteceu. 4xx só para uso incorreto da API."""
    return jsonify(res), (ok_status if res.get("ok", True) else fail_status)


def register_all(app: Flask) -> None:
    from . import admin, console, devices, dropzone, nettools, pc, pihole, presence, printer, routines, security, system, vip
    for m in (system, pc, devices, printer, pihole, nettools, dropzone, security, vip, routines, console, presence, admin):
        app.register_blueprint(m.bp)
