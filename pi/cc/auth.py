"""Autenticação por token com ESCOPOS (menor privilégio) + CORS restrito + limite de falhas por IP.

  api   acesso total (painel)
  hook  só gatilhos: /api/notificacao*, /rotina/*, /api/pc/wake, /api/pc/shutdown, /api/tablet/tela, /api/peripherals/report   (MacroDroid, Alexa/fauxmo)
  pc    só POST /api/pc/telemetry e /api/peripherals/report                                                                    (windows_agent.py)
  drop  só /api/dropzone/*                                                                           (QR code para convidados)

O token vai em  Authorization: Bearer <token>  ou  X-CC-Token: <token>  (nunca na URL).
"""
from __future__ import annotations

import hmac
import threading
import time

from flask import Flask, Response, jsonify, request

HOOK_EXACT = {
    ("POST", "/api/notificacao"), ("POST", "/api/notificacao/clear"),
    ("POST", "/api/pc/wake"), ("POST", "/api/pc/shutdown"), ("POST", "/api/tablet/tela"),
    ("POST", "/api/presence/wifi"), ("POST", "/api/presence/door"),
    ("POST", "/api/presence/away"), ("GET", "/api/presence/door-state"), ("POST", "/api/peripherals/report"),
}
PUBLIC_API = {"/api/health"}
FAIL_LIMIT, FAIL_WINDOW = 15, 60


def scope_allows(scope: str, method: str, path: str) -> bool:
    if scope == "api":
        return True
    if scope == "hook":
        return (method, path) in HOOK_EXACT or (method == "POST" and path.startswith("/rotina/"))
    if scope == "pc":
        return method == "POST" and path in ("/api/pc/telemetry", "/api/peripherals/report")
    if scope == "drop":
        return path.startswith("/api/dropzone/")
    return False


def identify(tokens: dict, given: str):
    """Compara com TODOS os tokens (tempo constante por comparação) e devolve o escopo, ou None."""
    found = None
    for scope, tok in tokens.items():
        if tok and hmac.compare_digest(tok.encode(), given.encode()):
            found = scope
    return found


class _Fails:
    def __init__(self):
        self._h: dict = {}
        self._lock = threading.Lock()

    def blocked(self, ip: str, now: float) -> bool:
        with self._lock:
            hits = [t for t in self._h.get(ip, []) if now - t < FAIL_WINDOW]
            if hits:
                self._h[ip] = hits
            else:
                self._h.pop(ip, None)
            return len(hits) >= FAIL_LIMIT

    def add(self, ip: str, now: float) -> None:
        with self._lock:
            self._h.setdefault(ip, []).append(now)
            if len(self._h) > 2000:
                self._h.pop(next(iter(self._h)))


def _err(status: int, msg: str) -> Response:
    r = jsonify({"ok": False, "erro": msg})
    r.status_code = status
    return r


def init_auth(app: Flask, cfg) -> None:
    fails = _Fails()

    @app.before_request
    def _gate():
        path = request.path
        if request.method == "OPTIONS":
            return Response(status=204)
        if not (path.startswith("/api/") or path.startswith("/rotina/")) or path in PUBLIC_API:
            return None
        now, ip = time.time(), request.remote_addr or "?"
        if fails.blocked(ip, now):
            return _err(429, "muitas tentativas; aguarde 1 minuto")
        h = request.headers.get("Authorization", "")
        given = h[7:].strip() if h.startswith("Bearer ") else request.headers.get("X-CC-Token", "").strip()
        scope = identify(cfg.tokens, given) if given else None
        if scope is None:
            fails.add(ip, now)
            return _err(401, "token ausente ou inválido")
        if not scope_allows(scope, request.method, path):
            return _err(403, "token sem permissão para esta rota")
        request.environ["cc.scope"] = scope
        return None

    @app.after_request
    def _headers(r: Response) -> Response:
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        if request.path.startswith(("/api/", "/rotina/")):
            r.headers["Cache-Control"] = "no-store"
        origin = (request.headers.get("Origin") or "").rstrip("/")
        if origin and origin in cfg.allowed_origins:           # painel hospedado no Render (HTTPS) chamando a Pi via Tailscale
            r.headers["Access-Control-Allow-Origin"] = origin
            r.headers["Vary"] = "Origin"
            r.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type, X-CC-Token"
            r.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
            r.headers["Access-Control-Max-Age"] = "600"
        return r
