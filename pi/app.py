#!/usr/bin/env python3
"""Command Center · Agente Local (Raspberry Pi 3). Flask + waitress, SQLite, sem frameworks pesados.

    cd pi && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    cp .env.example .env   # preencha
    .venv/bin/python app.py
"""
from __future__ import annotations

import logging
import os
import sys
import tempfile
from pathlib import Path

from flask import Flask, jsonify, send_from_directory
from werkzeug.exceptions import HTTPException

from cc.api import register_all
from cc.auth import init_auth
from cc.config import BASE, Config, ConfigError, load_dotenv
from cc.ctx import Ctx
from cc.db import DB
from cc.services import alexa, devices, lights, obs, pc, pihole, printer, routines, security, tablet, vip, weather
from cc.services.dropzone import Drop
from cc.services.presence import Presence

log = logging.getLogger("cc")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "connect-src 'self' https: http:; frame-src https: http:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")


def create_app(env=None, start_background: bool = True) -> Flask:
    if env is None:
        load_dotenv(BASE / ".env")
    cfg = Config(env)
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    tmp = cfg.data_dir / "tmp"                                       # uploads grandes vão p/ o disco, não p/ a RAM (/tmp pode ser tmpfs)
    tmp.mkdir(exist_ok=True)
    for f in tmp.iterdir():
        f.unlink(missing_ok=True)
    tempfile.tempdir = str(tmp)

    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = (cfg.drop_max_mb + 1) * 1024 * 1024
    init_auth(app, cfg)

    db = DB(cfg.data_dir / "command_center.db")
    sec = security.Security(db)
    ctx = Ctx(cfg=cfg, db=db, pc=pc.PCService(cfg), devices=devices.Devices(cfg), lights=lights.Lights(cfg),
              printer=printer.Printer(cfg), pihole=pihole.PiHole(cfg), tablet=tablet.Tablet(cfg), obs=obs.OBS(cfg),
              alexa=alexa.Alexa(cfg), weather=weather.Weather(cfg), drop=Drop(cfg, db), vip=vip.VIP(db, cfg.vip_ttl_h), security=sec)
    ctx.presence = Presence(cfg, on_arrive=lambda: routines.rotina_cheguei(ctx))
    app.extensions["cc"] = ctx
    register_all(app)

    if start_background and cfg.honeypot_on:
        ctx.honeypot = security.Honeypot(cfg, sec)
        ctx.honeypot.start()

    # ---- HUD estático (opcional): o tablet abre http://IP-DA-PI:PORTA/ na mesma origem (sem CORS/mixed content)
    if cfg.serve_web and (cfg.web_dir / "index.html").is_file():
        @app.get("/")
        def _index():
            return _static("index.html")

        @app.get("/<path:p>")
        def _static(p):
            r = send_from_directory(cfg.web_dir, p)
            r.headers["Content-Security-Policy"] = CSP
            if p in ("sw.js", "manifest.json", "index.html"):
                r.headers["Cache-Control"] = "no-cache"
            return r

    @app.errorhandler(HTTPException)
    def _http(e):
        return jsonify({"ok": False, "erro": e.description if e.code in (400, 404, 405, 413) else e.name}), e.code

    @app.errorhandler(Exception)
    def _boom(e):
        log.exception("erro não tratado")
        return jsonify({"ok": False, "erro": "erro interno"}), 500

    return app


def main() -> int:
    logging.basicConfig(level=os.environ.get("CC_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        app = create_app()
    except ConfigError as e:
        print(f"[erro de configuração] {e}", file=sys.stderr)
        return 2
    cfg = app.extensions["cc"].cfg
    from waitress import serve
    log.info("Command Center Pi em http://%s:%s (HUD %s)", cfg.host, cfg.port, "servido aqui" if cfg.serve_web else "desligado")
    serve(app, host=cfg.host, port=cfg.port, threads=cfg.threads, max_request_body_size=(cfg.drop_max_mb + 2) * 1024 * 1024,
          channel_timeout=120, ident="cc-pi")
    return 0


if __name__ == "__main__":
    sys.exit(main())
