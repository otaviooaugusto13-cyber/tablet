"""Testes do backend "só dados reais": rede, luzes verificadas, admin/diagnóstico/logs, periféricos, HUD, presença configurável.
Servidores/dispositivos usados aqui são SIMULADOS SÓ NOS TESTES (nada disso existe no código de produção)."""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import create_app                      # noqa: E402
from cc.services import netutil                 # noqa: E402
from cc.services import lights as lightsmod     # noqa: E402

API, HOOK, PCT, DROP = "a" * 32, "h" * 32, "p" * 32, "d" * 32


def H(t=API):
    return {"Authorization": f"Bearer {t}"}


def make_app(tmp_path, **extra):
    env = {"CC_API_TOKEN": API, "CC_HOOK_TOKEN": HOOK, "CC_PC_TOKEN": PCT, "CC_DROP_TOKEN": DROP, "CC_DATA_DIR": str(tmp_path),
           "CC_SERVE_WEB": "0", "CC_LIGHTS_FILE": str(tmp_path / "lights.json"), "CC_LIGHTS_VERIFY_S": "0.6", **extra}
    return create_app(env, start_background=False)


@pytest.fixture()
def app(tmp_path):
    return make_app(tmp_path)


@pytest.fixture()
def c(app):
    return app.test_client()


# ---------------------------------------------------------------- rede
ROUTE = ("Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
         "eth0\t00000000\t0103A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n"
         "wlan0\t00000000\t0203A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n")


def test_parse_route_prefers_lowest_metric():
    assert netutil.parse_proc_route(ROUTE) == {"gateway": "192.168.3.1", "iface": "eth0"}
    assert netutil.parse_ip_route("default via 192.168.3.1 dev wlan0 proto dhcp metric 600\n") == {"gateway": "192.168.3.1", "iface": "wlan0"}
    assert netutil.parse_proc_route("Iface\n") is None


def test_net_info_separates_lan_tailscale_gateway():
    ips = [{"iface": "lo", "ip": "127.0.0.1", "prefix": 8}, {"iface": "docker0", "ip": "172.17.0.1", "prefix": 16},
           {"iface": "wlan0", "ip": "192.168.3.19", "prefix": 24}, {"iface": "tailscale0", "ip": "100.101.102.103", "prefix": 32}]
    i = netutil.net_info(ips=ips, route={"gateway": "192.168.3.1", "iface": "wlan0"})
    assert i["lan"]["ip"] == "192.168.3.19" and i["lan"]["cidr"] == "192.168.3.0/24" and i["lan"]["iface"] == "wlan0"
    assert i["tailscale"] == {"ip": "100.101.102.103", "iface": "tailscale0"}
    assert i["gateway"]["ip"] == "192.168.3.1" and i["gateway"]["origem"] == "rota padrão"
    # override do .env vence a detecção
    assert netutil.net_info("10.0.0.1", ips=ips, route={})["gateway"] == {"ip": "10.0.0.1", "origem": "CC_GATEWAY"}


def test_ip_typo_is_flagged_and_fixed():
    info = netutil.net_info(ips=[{"iface": "wlan0", "ip": "192.168.3.50", "prefix": 24}], route={"gateway": "192.168.3.1", "iface": "wlan0"})
    assert netutil.ip_in_lan("192.68.3.19", info) is False
    assert netutil.suggest_ip("192.68.3.19", info) == "192.168.3.19"
    assert netutil.ip_in_lan("192.168.3.19", info) is True
    assert netutil.ip_in_lan("100.90.1.2", info) is True                      # Tailscale é aceito
    assert netutil.suggest_ip("10.9.9.9", info) is None


def test_network_info_endpoint_and_status(c):
    r = c.get("/api/network/info", headers=H()).get_json()
    assert {"lan", "tailscale", "gateway", "interfaces"} <= set(r)
    assert "rede" in c.get("/api/pi/status", headers=H()).get_json()


def test_lan_scan_rows_have_latency(monkeypatch):
    monkeypatch.setattr(netutil, "net_info", lambda *a, **k: {"lan": {"ip": "192.168.3.2", "cidr": "192.168.3.0/29", "mac": None}, "gateway": {"ip": "192.168.3.1"}})
    monkeypatch.setattr(netutil, "run", lambda *a, **k: (0, "192.168.3.1 dev x lladdr aa:bb:cc:dd:ee:ff REACHABLE\n"))
    monkeypatch.setattr(netutil, "_reverse_names", lambda ips, budget_s=2.5: {ip: "roteador" for ip in ips})
    fake = lambda h: {"ok": h in ("192.168.3.1", "192.168.3.2"), "ms": 4.2 if h.endswith(".1") else 0.3, "disponivel": True}   # noqa: E731
    netutil._scan_cache.update(ts=0, data=None)
    d = netutil.lan_scan(cache_s=0, ping_fn=fake)
    assert d["ok"] and [h["ip"] for h in d["hosts"]] == ["192.168.3.1", "192.168.3.2"]
    gw = d["hosts"][0]
    assert gw["mac"] == "AA:BB:CC:DD:EE:FF" and gw["ms"] == 4.2 and gw["papel"] == "Gateway" and gw["hostname"] == "roteador"


# ---------------------------------------------------------------- luzes
class _Light(BaseHTTPRequestHandler):
    state = {"on": False}
    log = []

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/status":
            return self._send(200, {"dev": {"ison": _Light.state["on"]}})
        self._send(404, {})

    def do_POST(self):
        _Light.log.append(self.path)
        if self.path == "/on":
            _Light.state["on"] = True
        elif self.path == "/off":
            _Light.state["on"] = False
        elif self.path == "/stuck":                       # responde 200 mas NÃO muda o estado
            pass
        elif self.path == "/boom":
            return self._send(500, {})
        self._send(200, {})


@pytest.fixture()
def lightsrv():
    _Light.state["on"] = False
    _Light.log.clear()
    srv = HTTPServer(("127.0.0.1", 0), _Light)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def write_lights(tmp_path, items):
    (tmp_path / "lights.json").write_text(json.dumps(items))


def test_lights_unconfigured_is_honest(c):
    r = c.get("/api/lights", headers=H()).get_json()
    assert r["estado"] == "AGUARDANDO CONFIGURAÇÃO" and r["luzes"] == []
    t = c.post("/api/lights/toggle", json={"id": "all", "on": True}, headers=H())
    assert t.status_code == 503 and t.get_json()["erro"]["codigo"] == "nao_configurado"
    assert c.post("/api/lights/test", json={}, headers=H()).get_json()["status"] == "unconfigured"


def test_lights_http_toggle_is_confirmed(tmp_path, lightsrv):
    write_lights(tmp_path, [{"id": "sala", "name": "Sala", "driver": "http", "on_url": lightsrv + "/on", "off_url": lightsrv + "/off",
                             "status_url": lightsrv + "/status", "status_path": "dev.ison"}])
    c = make_app(tmp_path).test_client()
    r = c.post("/api/lights/toggle", json={"id": "sala", "on": True}, headers=H())
    j = r.get_json()
    assert r.status_code == 200 and j["ok"] and j["resultados"][0]["confirmado"] is True and _Light.state["on"] is True
    st = c.get("/api/lights", headers=H()).get_json()["luzes"][0]
    assert st["estado"] == "ON"
    # alternar sem "on" inverte o estado REAL
    r = c.post("/api/lights/toggle", json={"id": "sala"}, headers=H())
    assert r.status_code == 200 and _Light.state["on"] is False
    t = c.post("/api/lights/test", json={}, headers=H()).get_json()
    assert t["status"] == "ok" and t["luzes"][0]["latencia_ms"] is not None
    assert _Light.log == ["/on", "/off"]                                       # o teste NÃO acionou nada


def test_lights_stuck_device_is_an_error_not_success(tmp_path, lightsrv):
    write_lights(tmp_path, [{"id": "x", "name": "Teimosa", "driver": "http", "on_url": lightsrv + "/stuck", "off_url": lightsrv + "/off",
                             "status_url": lightsrv + "/status", "status_path": "dev.ison"}])
    c = make_app(tmp_path).test_client()
    r = c.post("/api/lights/toggle", json={"id": "x", "on": True}, headers=H())
    assert r.status_code == 502
    assert r.get_json()["resultados"][0]["erro"]["codigo"] == "nao_confirmado"


def test_lights_http_without_status_is_flagged_unconfirmed(tmp_path, lightsrv):
    write_lights(tmp_path, [{"id": "x", "name": "Cega", "driver": "http", "on_url": lightsrv + "/on", "off_url": lightsrv + "/off"}])
    c = make_app(tmp_path).test_client()
    j = c.post("/api/lights/toggle", json={"id": "x", "on": True}, headers=H()).get_json()
    assert j["ok"] and j["resultados"][0]["confirmado"] is False


def test_lights_errors_map_to_http_codes(tmp_path, lightsrv):
    write_lights(tmp_path, [{"id": "boom", "name": "Erro", "driver": "http", "on_url": lightsrv + "/boom", "off_url": lightsrv + "/off"},
                            {"id": "dead", "name": "Morta", "driver": "http", "on_url": "http://127.0.0.1:1/on", "off_url": "http://127.0.0.1:1/off"}])
    c = make_app(tmp_path).test_client()
    assert c.post("/api/lights/toggle", json={"id": "boom", "on": True}, headers=H()).status_code == 502
    r = c.post("/api/lights/toggle", json={"id": "dead", "on": True}, headers=H())
    assert r.status_code == 502 and r.get_json()["resultados"][0]["erro"]["codigo"] == "ip_inalcancavel"
    assert c.post("/api/lights/toggle", json={"id": "nada", "on": True}, headers=H()).status_code == 404


def test_lights_invalid_entries_reported(tmp_path):
    write_lights(tmp_path, [{"id": "a", "name": "A", "driver": "tuya_local", "ip": "192.168.3.9"}, {"id": "b"}, {"id": "c", "name": "C", "driver": "zigbee"}])
    c = make_app(tmp_path).test_client()
    j = c.get("/api/lights", headers=H()).get_json()
    assert j["estado"] == "AGUARDANDO CONFIGURAÇÃO" and len(j["problemas"]) == 3
    assert "local_key" in j["problemas"][0]["motivo"]


class FakeTuya:
    """tinytuya falso (SÓ no teste): lâmpada que realmente guarda estado, ou offline."""
    instances = {}

    def __init__(self, did, ip, key, version=3.3):
        self.ip, self.on, self.ver = ip, False, version
        FakeTuya.instances[did] = self

    def set_socketTimeout(self, *a): pass
    def set_socketRetryLimit(self, *a): pass
    def set_socketPersistent(self, *a): pass

    def status(self):
        if self.ip == "192.168.3.250":
            return {"Error": "Network Error: Unable to Connect", "Err": "901"}
        if self.ip == "192.168.3.251":
            return {"Error": "Check device key or version", "Err": "914"}
        return {"dps": {"20": self.on, "22": 500}}

    def turn_on(self):
        self.on = True
        return {"dps": {"20": True}}

    def turn_off(self):
        self.on = False
        return {"dps": {"20": False}}

    def set_brightness_percentage(self, pct):
        return {"dps": {"22": pct * 10}}


def test_lights_tuya_local_with_fake_lib(tmp_path, monkeypatch):
    import tinytuya
    monkeypatch.setattr(tinytuya, "BulbDevice", FakeTuya)
    write_lights(tmp_path, [{"id": "q", "name": "Quarto", "ip": "192.168.3.40", "key": "k" * 16, "version": 3.4},
                            {"id": "off", "name": "Sumida", "ip": "192.168.3.250", "key": "k" * 16},
                            {"id": "key", "name": "ChaveRuim", "ip": "192.168.3.251", "key": "k" * 16}])
    c = make_app(tmp_path).test_client()
    j = c.post("/api/lights/toggle", json={"id": "q", "on": True}, headers=H()).get_json()
    assert j["ok"] and j["resultados"][0]["confirmado"] and FakeTuya.instances["q"].on is True
    st = {x["id"]: x for x in c.get("/api/lights", headers=H()).get_json()["luzes"]}
    assert st["q"]["estado"] == "ON" and st["q"]["brilho"] == 50
    assert st["off"]["estado"] == "OFFLINE" and st["off"]["erro"]["codigo"] == "ip_inalcancavel"
    assert st["key"]["erro"]["codigo"] == "auth"
    t = c.post("/api/lights/test", json={}, headers=H()).get_json()
    by = {x["id"]: x for x in t["luzes"]}
    assert t["status"] == "error" and by["q"]["status"] == "ok" and by["off"]["status"] == "error" and "inalcançável" in by["off"]["erro"]
    # "tudo": uma falha não esconde os sucessos
    r = c.post("/api/lights/toggle", json={"id": "all", "on": False}, headers=H())
    assert r.status_code == 502 and sum(x["ok"] for x in r.get_json()["resultados"]) == 1


class _Cloud(BaseHTTPRequestHandler):
    on = False
    seen = []

    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        _Cloud.seen.append(self.headers.get("Authorization"))
        if self.path.startswith("/devices/ok/status"):
            return self._send({"components": {"main": {"switch": {"switch": {"value": "on" if _Cloud.on else "off"}}}}})
        self._send({}, 404 if "/devices/" in self.path else 401)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        cmd = json.loads(self.rfile.read(n))["commands"][0]
        _Cloud.on = cmd["command"] == "on"
        self._send({"results": [{"status": "ACCEPTED"}]})


def test_lights_smartthings_and_bad_token(tmp_path):
    srv = HTTPServer(("127.0.0.1", 0), _Cloud)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        write_lights(tmp_path, [{"id": "ok", "name": "ST", "driver": "smartthings"}, {"id": "nope", "name": "Sem", "driver": "smartthings"}])
        c = make_app(tmp_path, CC_SMARTTHINGS_TOKEN="t" * 20, CC_SMARTTHINGS_URL=url).test_client()
        assert c.post("/api/lights/toggle", json={"id": "ok", "on": True}, headers=H()).status_code == 200
        r = c.post("/api/lights/toggle", json={"id": "nope", "on": True}, headers=H())
        assert r.status_code == 502 and r.get_json()["resultados"][0]["erro"]["codigo"] == "offline"
        c2 = make_app(tmp_path).test_client()                                # sem token
        assert c2.post("/api/lights/toggle", json={"id": "ok", "on": True}, headers=H()).status_code == 503
    finally:
        srv.shutdown()


# ---------------------------------------------------------------- admin: settings / logs / diagnóstico
def test_admin_requires_api_scope(c):
    for path in ("/api/admin/settings", "/api/admin/diagnostics", "/api/admin/logs", "/api/hud"):
        assert c.get(path).status_code == 401
        assert c.get(path, headers=H(HOOK)).status_code == 403
        assert c.get(path, headers=H(PCT)).status_code == 403


def test_settings_validate_apply_persist_and_reset(tmp_path):
    app = make_app(tmp_path)
    c = app.test_client()
    cfg = app.extensions["cc"].cfg
    r = c.put("/api/admin/settings", json={"stale_timeout_min": 90, "absence_timeout_min": 20, "pc_name": "Desktop", "alert_ram": 80,
                                           "modules": {"clima": False}, "theme_default": "light"}, headers=H())
    assert r.status_code == 200
    assert cfg.stale_timeout_s == 5400 and cfg.absence_timeout_s == 1200 and cfg.pc_name == "Desktop" and "clima" in cfg.modules_off
    assert app.extensions["cc"].presence.status()["tempos"]["sem_ping_min"] == 90
    for bad in ({"stale_timeout_min": -1}, {"stale_timeout_min": "x"}, {"alert_ram": 101}, {"foo": 1}, {"modules": {"nada": True}},
                {"theme_default": "azul"}, {"pi_url": "ftp://x"}, {"pc_name": ""}, {"door_buffer_s": True}):
        assert c.put("/api/admin/settings", json=bad, headers=H()).status_code == 400, bad
    assert cfg.stale_timeout_s == 5400                                         # inválido não altera nada
    # um valor inválido junto de um válido NÃO aplica o válido
    assert c.put("/api/admin/settings", json={"pc_name": "Outro", "alert_ram": 5}, headers=H()).status_code == 400 and cfg.pc_name == "Desktop"
    # persiste: novo app lê settings.json
    app2 = make_app(tmp_path)
    assert app2.extensions["cc"].cfg.pc_name == "Desktop" and app2.extensions["cc"].cfg.stale_timeout_s == 5400
    assert app2.extensions["cc"].presence.status()["tempos"]["ausencia_min"] == 20
    c.post("/api/admin/settings/reset", headers=H())
    assert app.extensions["cc"].cfg.pc_name == "PC Principal" and not (tmp_path / "settings.json").exists()


def test_logs_are_real_filtered_and_clearable(tmp_path):
    app = make_app(tmp_path, PHONE_LOCAL_IP="192.168.3.19")
    c = app.test_client()
    c.post("/api/presence/wifi", json={"status": "connected"}, headers=H(HOOK))
    c.post("/api/lights/toggle", json={"id": "all", "on": True}, headers=H())
    c.put("/api/admin/settings", json={"alert_ram": 70}, headers=H())
    allv = c.get("/api/admin/logs?limite=50", headers=H()).get_json()["eventos"]
    canais = {e["canal"] for e in allv}
    assert "presenca" in canais and "servicos" in canais
    assert all(e["canal"] == "presenca" for e in c.get("/api/admin/logs?filtro=presenca", headers=H()).get_json()["eventos"])
    assert c.get("/api/admin/logs?filtro=lixo", headers=H()).status_code == 400
    assert c.get("/api/admin/logs?limite=1", headers=H()).get_json()["eventos"].__len__() == 1
    assert c.delete("/api/admin/logs", headers=H()).get_json()["removidos"] >= 2
    assert c.get("/api/admin/logs", headers=H()).get_json()["eventos"] == []
    # persistência em disco e rotação de tamanho
    from cc.services.events import EventLog
    e = EventLog(tmp_path / "e.jsonl", 50)
    for i in range(10):
        e.add("rede", "info", f"m{i}")
    assert [x["msg"] for x in EventLog(tmp_path / "e.jsonl", 50).list(limit=3)] == ["m9", "m8", "m7"]


def test_diagnostics_statuses_and_warnings(tmp_path):
    app = make_app(tmp_path, PHONE_LOCAL_IP="192.168.3.19")
    c = app.test_client()
    j = c.get("/api/admin/diagnostics", headers=H()).get_json()
    by = {m["id"]: m for m in j["modulos"]}
    assert set(by) >= {"pc", "notebook", "luzes", "porta", "celular", "voicemonkey", "hub", "pihole", "impressora", "perifericos"}
    assert all(m["status"] in ("ok", "error", "unconfigured") for m in j["modulos"])
    for k in ("voicemonkey", "hub", "pihole", "luzes", "notebook", "perifericos", "porta"):
        assert by[k]["status"] == "unconfigured" and by[k]["erro"], k        # nada configurado = nunca "ok"
    assert c.post("/api/admin/test/inexistente", headers=H()).status_code == 404
    one = c.post("/api/admin/test/voicemonkey", json={}, headers=H()).get_json()
    assert one["status"] == "unconfigured" and one["ok"] is False


def test_config_warning_for_typo_ip(tmp_path, monkeypatch):
    monkeypatch.setattr(netutil, "net_info", lambda *a, **k: {"lan": {"ip": "192.168.3.50", "cidr": "192.168.3.0/24", "iface": "wlan0", "mac": None},
                                                             "gateway": {"ip": "192.168.3.1"}, "tailscale": None, "interfaces": []})
    app = make_app(tmp_path, PHONE_LOCAL_IP="192.68.3.19")
    w = app.test_client().get("/api/admin/diagnostics", headers=H()).get_json()["avisos"]
    assert w and "192.168.3.19" in w[0]["mensagem"] and w[0]["variavel"] == "PHONE_LOCAL_IP"


def test_voicemonkey_failure_is_not_success(tmp_path):
    class VM(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_POST(self):
            self.send_response(401); self.end_headers()
    srv = HTTPServer(("127.0.0.1", 0), VM)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        app = make_app(tmp_path, CC_VOICEMONKEY_TOKEN="t" * 12, CC_VOICEMONKEY_DEVICE="eco", CC_VOICEMONKEY_URL=f"http://127.0.0.1:{srv.server_port}/announce")
        r = app.test_client().post("/api/admin/test/voicemonkey", json={"speak": True}, headers=H()).get_json()
        assert r["status"] == "error" and "token recusado" in r["erro"]
    finally:
        srv.shutdown()


# ---------------------------------------------------------------- periféricos
def test_peripherals_only_with_real_source(c, app):
    assert c.get("/api/peripherals", headers=H()).get_json()["itens"] == []
    hud = c.get("/api/hud", headers=H()).get_json()["modulos"]["perifericos"]
    assert hud["estado"] == "unconfigured" and hud["visivel"] is False
    ok = c.post("/api/peripherals/report", headers=H(HOOK), json={"fonte": "kdeconnect", "dispositivos": [
        {"nome": "Relógio", "tipo": "relogio", "bateria": 61, "carregando": False}]})
    assert ok.status_code == 200
    it = c.get("/api/peripherals", headers=H()).get_json()["itens"]
    assert len(it) == 1 and it[0]["bateria"] == 61 and it[0]["fonte"] == "kdeconnect"
    assert c.get("/api/hud?fresh=1", headers=H()).get_json()["modulos"]["perifericos"]["visivel"] is True
    for bad in ({"fonte": "x", "dispositivos": [{"nome": "M", "bateria": 101}]}, {"fonte": "x", "dispositivos": [{"nome": "M", "bateria": True}]},
                {"fonte": "x", "dispositivos": [{"nome": "M", "tipo": "geladeira"}]}, {"dispositivos": [{"nome": "M"}]}, {"fonte": "x", "dispositivos": []}):
        assert c.post("/api/peripherals/report", headers=H(HOOK), json=bad).status_code == 400, bad
    assert c.post("/api/peripherals/report", headers=H(DROP), json={"fonte": "x", "dispositivos": [{"nome": "a"}]}).status_code == 403
    # sem sinal por TTL: some do HUD (fica só no Admin)
    app.extensions["cc"].cfg.periph_ttl_s = 30
    for v in app.extensions["cc"].peripherals._items.values():
        v["ts"] -= 100
    snap = c.get("/api/peripherals", headers=H()).get_json()
    assert snap["itens"] == [] and len(snap["sem_sinal"]) == 1


# ---------------------------------------------------------------- HUD dinâmico (PC / notebook)
class _Agent(BaseHTTPRequestHandler):
    up = True

    def log_message(self, *a): pass

    def do_GET(self):
        if self.path == "/api/stats" and _Agent.up:
            b = json.dumps({"cpu": 12.5, "cpu_temp": 55, "ram": 40.0, "ram_used": 6.4, "ram_total": 16.0, "disk": 70, "disk_used": 300, "disk_total": 512,
                            "gpu": None, "net": {"down": 1.5, "up": 0.2}, "battery": {"percent": 83, "plugged": False}, "host": "NB"}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        else:
            self.send_response(503); self.end_headers()


def test_notebook_card_appears_and_disappears(tmp_path):
    srv = HTTPServer(("127.0.0.1", 0), _Agent)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        app = make_app(tmp_path, CC_NOTEBOOK_AGENT_URL=f"http://127.0.0.1:{srv.server_port}", CC_NOTEBOOK_NAME="Dell")
        c = app.test_client()
        _Agent.up = True
        nb = c.get("/api/hud?fresh=1", headers=H()).get_json()["modulos"]["notebook"]
        assert nb["estado"] == "online" and nb["visivel"] and nb["dados"]["bateria"]["percent"] == 83 and nb["origem"] == "agent.py" and nb["nome"] == "Dell"
        app.extensions["cc"].machines._cache.clear()
        _Agent.up = False
        nb = c.get("/api/hud?fresh=1", headers=H()).get_json()["modulos"]["notebook"]
        assert nb["estado"] == "offline" and nb["visivel"] is False and nb["dados"] is None and nb["motivo"]
        # PC sem nenhuma fonte: não inventa nada
        pc = c.get("/api/hud", headers=H()).get_json()["modulos"]["pc"]
        assert pc["estado"] in ("offline", "unconfigured") and pc["dados"] is None
        # escondido no Admin: online mas invisível
        _Agent.up = True
        app.extensions["cc"].machines._cache.clear()
        c.put("/api/admin/settings", json={"modules": {"notebook": False}}, headers=H())
        nb = c.get("/api/hud?fresh=1", headers=H()).get_json()["modulos"]["notebook"]
        assert nb["estado"] == "online" and nb["visivel"] is False and nb["escondido"] is True
    finally:
        srv.shutdown()


def test_pc_telemetry_feeds_hud_and_alerts(c, app):
    r = c.post("/api/pc/telemetry", headers=H(PCT), json={"host": "PC", "cpu": {"percent": 10, "temp_c": 91}, "ram": {"percent": 30}})
    assert r.status_code == 200
    j = c.get("/api/hud?fresh=1", headers=H()).get_json()
    assert j["modulos"]["pc"]["estado"] == "online" and j["modulos"]["pc"]["origem"] == "windows_agent"
    assert any("CPU" in a["msg"] for a in j["alertas"])


def test_hud_has_only_real_modules(c):
    j = c.get("/api/hud", headers=H()).get_json()
    assert set(j["modulos"]) == {"pc", "notebook", "presenca", "luzes", "rede", "impressora", "pihole", "perifericos", "pi", "clima"}
    assert j["modulos"]["presenca"]["visivel"] and j["modulos"]["pi"]["visivel"]
    assert not j["modulos"]["luzes"]["visivel"] and not j["modulos"]["impressora"]["visivel"]


# ---------------------------------------------------------------- presença
def test_presence_stale_timeout_configurable_at_runtime(tmp_path):
    app = make_app(tmp_path, PHONE_LOCAL_IP="192.168.3.19", STALE_TIMEOUT_MINUTES="0")
    ctx = app.extensions["cc"]
    assert ctx.presence.status()["tempos"]["sem_ping_min"] == 0
    r = app.test_client().put("/api/admin/settings", json={"stale_timeout_min": 120}, headers=H())
    assert r.status_code == 200 and ctx.presence.status()["tempos"]["sem_ping_min"] == 120
    assert "watch" in ctx.presence._timers            # vigilância ligada sem reiniciar
    ctx.presence.reconfigure.__self__._cancel("watch")
