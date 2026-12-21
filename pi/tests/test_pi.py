"""Testes dos pontos sensíveis: auth/escopos, command injection, allowlist do console, VIP, telemetria, Dropzone, honeypot.
Rodar:  cd pi && .venv/bin/pip install pytest && .venv/bin/python -m pytest -q"""
import io
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import create_app                      # noqa: E402
from cc.services import nettools, netutil, routines, vip as vipmod   # noqa: E402
from cc.services.pc import clean_payload        # noqa: E402
from cc.services.security import Honeypot       # noqa: E402

API, HOOK, PCT, DROP = "a" * 32, "h" * 32, "p" * 32, "d" * 32


@pytest.fixture()
def app(tmp_path):
    env = {"CC_API_TOKEN": API, "CC_HOOK_TOKEN": HOOK, "CC_PC_TOKEN": PCT, "CC_DROP_TOKEN": DROP,
           "CC_DATA_DIR": str(tmp_path), "CC_SERVE_WEB": "0", "CC_PUBLIC_URL": "http://pi.local:5055", "CC_LIGHTS_FILE": str(tmp_path / "none.json")}
    return create_app(env, start_background=False)


@pytest.fixture()
def c(app):
    return app.test_client()


def H(tok):
    return {"Authorization": f"Bearer {tok}"}


# ---------------------------------------------------------------- auth / escopos
def test_requires_token(c):
    assert c.get("/api/pi/status").status_code == 401
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/pi/status", headers=H("x" * 32)).status_code == 401


def test_scopes(c):
    assert c.get("/api/pi/status", headers=H(HOOK)).status_code == 403            # hook não lê status
    assert c.post("/api/notificacao", json={"remetente": "x"}, headers=H(HOOK)).status_code == 200
    assert c.post("/api/pc/telemetry", json={}, headers=H(PCT)).status_code == 200
    assert c.get("/api/pc/telemetry", headers=H(PCT)).status_code == 403          # agente do PC não lê nada
    assert c.get("/api/dropzone/files", headers=H(DROP)).status_code == 200
    assert c.post("/api/console/exec", json={"comando": "help"}, headers=H(DROP)).status_code == 403
    assert c.post("/api/console/exec", json={"comando": "help"}, headers=H(API)).status_code == 200


def test_x_cc_token_header(c):
    assert c.get("/api/config", headers={"X-CC-Token": API}).status_code == 200


def test_rate_limit_on_failures(c):
    codes = [c.get("/api/pi/status", headers=H("z" * 32)).status_code for _ in range(20)]
    assert 429 in codes


def test_short_or_duplicate_tokens_refused(tmp_path):
    from cc.config import Config, ConfigError
    with pytest.raises(ConfigError):
        Config({"CC_API_TOKEN": "curto", "CC_DATA_DIR": str(tmp_path)})
    with pytest.raises(ConfigError):
        Config({"CC_API_TOKEN": API, "CC_HOOK_TOKEN": API, "CC_DATA_DIR": str(tmp_path)})


def test_cors_only_for_allowed_origin(tmp_path):
    env = {"CC_API_TOKEN": API, "CC_DATA_DIR": str(tmp_path), "CC_ALLOWED_ORIGINS": "https://painel.exemplo.app", "CC_SERVE_WEB": "0"}
    cl = create_app(env, start_background=False).test_client()
    ok = cl.get("/api/health", headers={"Origin": "https://painel.exemplo.app"})
    bad = cl.get("/api/health", headers={"Origin": "https://evil.example"})
    assert ok.headers.get("Access-Control-Allow-Origin") == "https://painel.exemplo.app"
    assert "Access-Control-Allow-Origin" not in bad.headers
    assert cl.options("/api/pc/wake", headers={"Origin": "https://painel.exemplo.app"}).status_code == 204


# ---------------------------------------------------------------- command injection
@pytest.mark.parametrize("bad", ["8.8.8.8; rm -rf /", "a.com && id", "$(whoami)", "`id`", "-oProxyCommand=x", "a b", "a.com|cat", "", "http://x.com", "a.com\nid", "../etc/passwd", "x" * 300])
def test_valid_host_rejects_injection(bad):
    assert netutil.valid_host(bad) is None


@pytest.mark.parametrize("good", ["8.8.8.8", "steampowered.com", "store.steampowered.com", "2001:4860:4860::8888", "localhost", "RASPBERRYPI"])
def test_valid_host_accepts(good):
    assert netutil.valid_host(good)


def test_nettools_endpoint_blocks_injection(c):
    for payload in ({"ferramenta": "ping", "alvo": "8.8.8.8; id"}, {"ferramenta": "rm", "alvo": "8.8.8.8"},
                    {"ferramenta": "portas", "alvo": "127.0.0.1", "portas": "22; id"}, {"ferramenta": "portas", "alvo": "127.0.0.1", "portas": "1,2,3,4,5,6,7,8,9,10,11"}):
        r = c.post("/api/nettools/run", json=payload, headers=H(API))
        assert r.status_code == 400, payload


def test_never_shell_true():
    import ast
    for p in (Path(__file__).resolve().parent.parent / "cc").rglob("*.py"):
        for node in ast.walk(ast.parse(p.read_text())):
            if isinstance(node, ast.Call):
                assert not any(k.arg == "shell" and getattr(k.value, "value", None) is True for k in node.keywords), p
                assert not (isinstance(node.func, ast.Attribute) and node.func.attr in ("system", "popen") and getattr(node.func.value, "id", "") == "os"), p


def test_portcheck_real_socket():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    port = s.getsockname()[1]
    r = nettools.run_tool("portas", "127.0.0.1", str(port))
    s.close()
    assert r["ok"] and "ABERTA" in r["saida"]


# ---------------------------------------------------------------- console allowlist
def test_console_allowlist(c):
    def ex(cmd):
        return c.post("/api/console/exec", json={"comando": cmd}, headers=H(API)).get_json()
    assert not ex("rm -rf /")["ok"]
    assert not ex("bash -c id")["ok"]
    assert "não permitido" in ex("cat /etc/passwd")["saida"]
    assert not ex("ping 8.8.8.8; id")["ok"]
    r = ex("shutdown pc")
    assert not r["ok"] and "confirmar" in r["saida"]                       # sem confirmação não executa
    assert "AGUARDANDO" in ex("shutdown pc confirmar")["saida"] or not ex("shutdown pc confirmar")["ok"]
    assert ex("help")["ok"]
    assert ex("status pc")["ok"]


def test_shutdown_requires_confirm_on_server(c):
    assert c.post("/api/pc/shutdown", json={}, headers=H(API)).status_code == 400
    assert c.post("/api/protocolos/boa-noite", json={}, headers=H(API)).status_code == 400
    assert c.post("/api/octoprint/command", json={"cmd": "cancel"}, headers=H(API)).status_code == 400


# ---------------------------------------------------------------- estados honestos (sem config)
def test_honest_states_without_config(c):
    d = c.get("/api/devices/status", headers=H(API)).get_json()
    assert d["ps5"]["estado"] == d["switch"]["estado"] == d["obs"]["estado"] == "AGUARDANDO CONFIGURAÇÃO"
    assert c.get("/api/octoprint/status", headers=H(API)).get_json()["estado"] == "AGUARDANDO CONFIGURAÇÃO"
    assert c.get("/api/pihole/status", headers=H(API)).get_json()["estado"] == "AGUARDANDO CONFIGURAÇÃO"
    assert c.get("/api/lights", headers=H(API)).get_json()["estado"] == "AGUARDANDO CONFIGURAÇÃO"
    t = c.get("/api/pc/telemetry", headers=H(API)).get_json()
    assert t["recebido"] is False and "dados" not in t
    assert c.post("/api/pc/wake", headers=H(API)).status_code == 503
    r = c.post("/api/tablet/tela", json={"acao": "on"}, headers=H(API)).get_json()
    assert r["ok"] is False and r["estado"] == "AGUARDANDO CONFIGURAÇÃO"


# ---------------------------------------------------------------- telemetria do PC
def test_telemetry_whitelist_and_ranges(c):
    payload = {"host": "PC", "uptime_s": 100, "cpu": {"percent": 12.5, "temp_c": 999, "evil": "x"}, "ram": {"percent": "x"},
               "gpu": {"nome": "RTX 3060", "percent": 40, "temp_c": 61}, "rede": {"rx_bps": 1000, "tx_bps": -5}, "__proto__": {"a": 1}}
    assert c.post("/api/pc/telemetry", json=payload, headers=H(PCT)).status_code == 200
    t = c.get("/api/pc/telemetry", headers=H(API)).get_json()
    d = t["dados"]
    assert t["online"] and d["cpu"]["percent"] == 12.5
    assert d["cpu"]["temp_c"] is None and d["ram"]["percent"] is None and d["rede"]["tx_bps"] is None     # fora da faixa/tipo => None, nunca inventado
    assert "evil" not in d["cpu"] and "__proto__" not in d
    assert c.post("/api/pc/telemetry", data="x" * 9000, content_type="application/json", headers=H(PCT)).status_code == 413
    assert c.post("/api/pc/telemetry", json=[1, 2], headers=H(PCT)).status_code == 400


def test_telemetry_goes_stale(app, c):
    c.post("/api/pc/telemetry", json={"host": "PC"}, headers=H(PCT))
    app.extensions["cc"].pc._ts -= 60
    t = c.get("/api/pc/telemetry", headers=H(API)).get_json()
    assert t["online"] is False and t["dados"] is None and t["estado"] == "OFFLINE"


def test_clean_payload_rejects_nan():
    assert clean_payload({"cpu": {"percent": float("nan")}})["cpu"]["percent"] is None


# ---------------------------------------------------------------- VIP + notificações
def test_vip_matching_and_privacy(c):
    for n in ("Lívia", "Iara", "Eduardo"):
        assert c.post("/api/vip", json={"nome": n}, headers=H(API)).status_code == 201
    assert c.post("/api/vip", json={"nome": "Iara"}, headers=H(API)).status_code == 400          # duplicado
    assert c.post("/api/vip", json={"nome": "<script>"}, headers=H(API)).status_code == 400
    assert c.post("/api/notificacao", json={"remetente": "livia souza"}, headers=H(HOOK)).get_json()["vip"] is True
    assert c.post("/api/notificacao", json={"remetente": "Banco Qualquer"}, headers=H(HOOK)).get_json()["vip"] is False
    v = c.get("/api/vip", headers=H(API)).get_json()
    assert [p["nome"] for p in v["pendentes"]] == ["Lívia"]                                    # não-VIP nem foi gravado
    c.post("/api/notificacao/clear", json={}, headers=H(HOOK))
    assert c.get("/api/vip", headers=H(API)).get_json()["pendentes"] == []
    c.delete(f"/api/vip/{v['vips'][0]['id']}", headers=H(API))
    assert len(c.get("/api/vip", headers=H(API)).get_json()["vips"]) == 2


def test_vip_norm():
    assert vipmod.norm("Lívia") == ["livia"]


# ---------------------------------------------------------------- Dropzone
def test_dropzone_roundtrip_and_traversal(c):
    r = c.post("/api/dropzone/upload", data={"file": (io.BytesIO(b"ola"), "../../etc/passwd")}, headers=H(DROP), content_type="multipart/form-data")
    assert r.status_code == 200
    fid = r.get_json()["salvos"][0]["id"]
    assert r.get_json()["salvos"][0]["name"] == "passwd"
    dl = c.get(f"/api/dropzone/download/{fid}", headers=H(DROP))
    assert dl.data == b"ola" and "attachment" in dl.headers["Content-Disposition"]
    assert c.get("/api/dropzone/download/../../etc/passwd", headers=H(DROP)).status_code == 404
    assert c.get("/api/dropzone/download/" + "0" * 32, headers=H(DROP)).status_code == 404
    c.post("/api/dropzone/clipboard", json={"texto": "https://exemplo.com"}, headers=H(DROP))
    assert len(c.get("/api/dropzone/clipboard", headers=H(DROP)).get_json()["itens"]) == 1
    assert c.delete("/api/dropzone/clear", headers=H(DROP)).get_json()["removidos"] == 1
    assert c.get("/api/dropzone/files", headers=H(DROP)).get_json()["arquivos"] == []


def test_dropzone_qr_has_guest_fragment(c):
    j = c.get("/api/dropzone/qr", headers=H(API)).get_json()
    assert j["ok"] and j["svg"].startswith("<svg") and j["convidado"] is True


# ---------------------------------------------------------------- honeypot / alerta
def test_honeypot_scan_detection(app):
    ctx = app.extensions["cc"]
    hp = Honeypot(ctx.cfg, ctx.security)
    hp._own.update(ts=time.time(), ips=set())
    for port in (2222, 2323, 3389):
        hp._on_hit("192.168.0.77", port)
    hp._on_hit("192.168.0.77", 2222)                                  # repetição não duplica (agrega count)
    a = ctx.security.list()
    kinds = {x["kind"] for x in a["alertas"]}
    assert kinds == {"honeypot", "portscan"} and a["nao_reconhecidos"] == 4
    assert next(x for x in a["alertas"] if x["kind"] == "honeypot" and x["port"] == 2222)["count"] == 2
    assert ctx.security.ack("all") == 4 and ctx.security.list()["nao_reconhecidos"] == 0


def test_honeypot_ignores_own_and_listed(app):
    ctx = app.extensions["cc"]
    hp = Honeypot(ctx.cfg, ctx.security)
    hp._own.update(ts=time.time(), ips={"192.168.0.5"})
    hp._on_hit("127.0.0.1", 2222)
    hp._on_hit("192.168.0.5", 2222)
    assert ctx.security.list()["alertas"] == []


def test_honeypot_real_socket(tmp_path):
    import socket
    env = {"CC_API_TOKEN": API, "CC_DATA_DIR": str(tmp_path), "CC_SERVE_WEB": "0", "CC_HONEYPOT_PORTS": "47321"}
    app = create_app(env, start_background=False)
    ctx = app.extensions["cc"]
    hp = Honeypot(ctx.cfg, ctx.security)
    hp._own.update(ts=time.time() + 999, ips=set())                  # nada é "próprio": conexão local conta
    hp.cfg = type("C", (), {**{k: getattr(ctx.cfg, k) for k in ("honeypot_ports", "scan_threshold", "scan_window_s")}, "honeypot_ignore": []})()
    hp.start()
    time.sleep(0.4)
    assert hp.bound == [47321]
    s = socket.create_connection(("127.0.0.1", 47321), timeout=2)
    assert s.recv(10) == b""                                          # a isca fecha sem responder nada
    s.close()
    hp.stop()


# ---------------------------------------------------------------- frases da Alexa
def test_phrases():
    assert routines.frase_vips([]) == ""                              # sem VIP: não fala de mensagens
    assert routines.frase_vips([{"nome": "Lívia"}]) == "Você tem mensagem de Lívia."
    assert routines.frase_vips([{"nome": "Lívia"}, {"nome": "Iara"}, {"nome": "Eduardo"}]) == "Você tem mensagens de Lívia, Iara e Eduardo."
    assert routines.frase_impressora({"estado": "ONLINE", "imprimindo": False}, "Neptune") == ""
    f = routines.frase_impressora({"imprimindo": True, "progresso": 43.2, "restante_s": 4320}, "Neptune 3")
    assert "43 por cento" in f and "1 hora e 12 minutos" in f
    w = {"ok": True, "temp_c": 22, "condicao": "nublado", "max_c": 29, "min_c": 18, "chuva_pct": 60}
    assert "60% de chance de chuva" in routines.frase_clima(w, "Itapira") and "guarda-chuva" in routines.frase_clima(w, "Itapira")
    assert "Não consegui" in routines.frase_clima({"ok": False}, "Itapira")


def test_bom_dia_without_tokens_falls_back_to_log(c, monkeypatch):
    from cc.services import weather
    monkeypatch.setattr(weather.requests, "get", lambda *a, **k: (_ for _ in ()).throw(weather.requests.ConnectionError()))
    r = c.post("/rotina/bom-dia", headers=H(HOOK)).get_json()
    assert r["alexa"]["enviado"] is False and "AGUARDANDO" in r["alexa"]["motivo"]
    assert "Bom dia." in r["frase"] and "Não consegui consultar o clima" in r["frase"]
    assert "mensagem" not in r["frase"]


# ---------------------------------------------------------------- OctoPrint: travas
def test_printer_guards(app, monkeypatch):
    ctx = app.extensions["cc"]
    ctx.cfg.octo_key = "k"
    p = ctx.printer
    monkeypatch.setattr(p, "status", lambda: {"estado": "ONLINE", "conectada": True, "imprimindo": True, "pausada": False})
    assert "bloqueado" in p.command("home")["detalhe"]
    assert "bloqueado" in p.command("preheat_pla")["detalhe"]
    assert p.command("cancel")["precisa_confirmar"] is True
    assert p.command("rm -rf")["detalhe"] == "comando não permitido"
    monkeypatch.setattr(p, "status", lambda: {"estado": "ONLINE", "conectada": True, "imprimindo": False, "pausada": False})
    assert "não há impressão" in p.command("pause")["detalhe"]


# ---------------------------------------------------------------- OctoPrint / Pi-hole contra servidores FALSOS (só nos testes)
import json as _json
import threading as _th
from http.server import BaseHTTPRequestHandler, HTTPServer


def _fake(routes: dict, log: list):
    class Hd(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _do(self):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n).decode() if n else ""
            log.append((self.command, self.path.split("?")[0], raw, self.headers.get("X-Api-Key"), self.headers.get("X-FTL-SID")))
            code, data = routes.get((self.command, self.path.split("?")[0]), (404, {}))
            b = _json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        do_GET = do_POST = do_DELETE = _do
    srv = HTTPServer(("127.0.0.1", 0), Hd)
    _th.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


def test_octoprint_parsing_and_commands(tmp_path):
    log = []
    srv, url = _fake({
        ("GET", "/api/connection"): (200, {"current": {"state": "Printing", "port": "/dev/ttyUSB0"}}),
        ("GET", "/api/job"): (200, {"state": "Printing", "job": {"file": {"name": "cubo.gcode"}}, "progress": {"completion": 43.21, "printTimeLeft": 4320, "printTime": 900}}),
        ("GET", "/api/printer"): (200, {"temperature": {"tool0": {"actual": 199.5, "target": 200}, "bed": {"actual": 59.0, "target": 60}}, "state": {"flags": {"printing": True}}}),
        ("POST", "/api/job"): (204, {}),
    }, log)
    env = {"CC_API_TOKEN": API, "CC_DATA_DIR": str(tmp_path), "CC_SERVE_WEB": "0", "CC_OCTOPRINT_URL": url, "CC_OCTOPRINT_API_KEY": "KEY123"}
    cl = create_app(env, start_background=False).test_client()
    s = cl.get("/api/octoprint/status", headers=H(API)).get_json()
    assert s["estado"] == "ONLINE" and s["imprimindo"] and s["progresso"] == 43.2 and s["restante_s"] == 4320
    assert s["bico"] == {"atual": 199.5, "alvo": 200} and s["mesa"]["alvo"] == 60
    assert log[0][3] == "KEY123"                                                  # X-Api-Key enviado
    assert cl.post("/api/octoprint/command", json={"cmd": "home"}, headers=H(API)).status_code == 409   # impressão em andamento
    assert cl.post("/api/octoprint/command", json={"cmd": "pause"}, headers=H(API)).get_json()["ok"]
    assert cl.post("/api/octoprint/command", json={"cmd": "cancel", "confirm": True}, headers=H(API)).get_json()["ok"]
    posts = [(p, _json.loads(b)) for m, p, b, *_ in log if m == "POST"]
    assert ("/api/job", {"command": "pause", "action": "pause"}) in posts and ("/api/job", {"command": "cancel"}) in posts
    srv.shutdown()


def test_octoprint_offline_and_disconnected(tmp_path):
    env = {"CC_API_TOKEN": API, "CC_DATA_DIR": str(tmp_path), "CC_SERVE_WEB": "0", "CC_OCTOPRINT_URL": "http://127.0.0.1:9", "CC_OCTOPRINT_API_KEY": "K"}
    cl = create_app(env, start_background=False).test_client()
    s = cl.get("/api/octoprint/status", headers=H(API)).get_json()
    assert s["estado"] == "OFFLINE" and "inacessível" in s["motivo"]


def test_pihole_v6_flow(tmp_path):
    log = []
    q = [{"time": 3, "domain": "ads.example", "type": "A", "status": "GRAVITY"}, {"time": 5, "domain": "ok.example", "type": "A", "status": "FORWARDED"},
         {"time": 9, "domain": "track.example", "type": "AAAA", "status": "REGEX"}]
    srv, url = _fake({
        ("POST", "/api/auth"): (200, {"session": {"valid": True, "sid": "SID1", "validity": 300}}),
        ("GET", "/api/stats/summary"): (200, {"queries": {"total": 1000, "blocked": 250, "percent_blocked": 25.0}, "gravity": {"domains_being_blocked": 99000}, "clients": {"active": 7}}),
        ("GET", "/api/dns/blocking"): (200, {"blocking": "enabled", "timer": None}),
        ("POST", "/api/dns/blocking"): (200, {"blocking": "disabled", "timer": 300}),
        ("GET", "/api/queries"): (200, {"queries": q}),
    }, log)
    env = {"CC_API_TOKEN": API, "CC_DATA_DIR": str(tmp_path), "CC_SERVE_WEB": "0", "CC_PIHOLE_URL": url, "CC_PIHOLE_PASSWORD": "apppass"}
    cl = create_app(env, start_background=False).test_client()
    s = cl.get("/api/pihole/status", headers=H(API)).get_json()
    assert s["estado"] == "ONLINE" and s["bloqueadas"] == 250 and s["bloqueio"] == "enabled"
    t = cl.get("/api/pihole/tail", headers=H(API)).get_json()
    assert [i["dominio"] for i in t["itens"]] == ["track.example", "ads.example"]       # só bloqueados, mais recente primeiro
    assert cl.post("/api/pihole/pause", headers=H(API)).get_json()["ok"]
    body = next(_json.loads(b) for m, p, b, *_ in log if m == "POST" and p == "/api/dns/blocking")
    assert body == {"blocking": False, "timer": 300}
    assert all(sid == "SID1" for m, p, b, k, sid in log if p != "/api/auth")            # sessão reaproveitada
    assert sum(1 for m, p, *_ in log if p == "/api/auth") == 1
    srv.shutdown()
