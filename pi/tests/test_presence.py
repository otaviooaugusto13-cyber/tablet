import time

from cc.services import presence as P
from test_pi import API, HOOK, H, create_app


def make(tmp_path, door):
    app = create_app({"CC_API_TOKEN": API, "CC_HOOK_TOKEN": HOOK, "CC_DATA_DIR": str(tmp_path), "CC_SERVE_WEB": "0",
                      "USE_DOOR_SENSOR": door}, start_background=False)
    p = app.extensions["cc"].presence
    fired = []
    p.on_arrive = lambda: fired.append(1)
    return app.test_client(), p, fired


def post(c, rota, **j):
    return c.post(f"/api/presence/{rota}", json=j, headers=H(HOOK)).get_json()


def test_wifi_puro_dispara_uma_vez(tmp_path):
    c, p, fired = make(tmp_path, "false")
    p.reset()
    post(c, "wifi", status="connected")
    post(c, "wifi", status="connected")
    post(c, "door", event="open")
    time.sleep(0.1)
    assert fired == [1] and p.status()["estado"] == P.EM_CASA


def test_sensor_de_porta(tmp_path):
    c, p, fired = make(tmp_path, "true")
    p.reset()
    assert post(c, "wifi", status="connected")["estado"] == P.AGUARDANDO_PORTA
    post(c, "door", event="open")
    post(c, "door", event="open")
    time.sleep(0.1)
    assert fired == [1]


def test_ausencia_e_reconexao_rapida(tmp_path):
    c, p, _ = make(tmp_path, "false")
    post(c, "wifi", status="disconnected")
    post(c, "wifi", status="connected")
    assert p.status()["ausente_em"] is None and p.status()["estado"] == P.EM_CASA
    post(c, "wifi", status="disconnected")
    p._absence_expired(p.d["wifi_lost_at"])
    assert p.status()["estado"] == P.AUSENTE
    assert make(tmp_path, "false")[1].status()["estado"] == P.AUSENTE   # persiste após reinício


def test_porta_antes_do_wifi(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DOOR_GRACE_S", 0.2)
    c, p, fired = make(tmp_path, "true")
    p.reset()
    post(c, "door", event="open")
    post(c, "wifi", status="connected")
    time.sleep(0.5)
    assert fired == [1] and p.status()["estado"] == P.EM_CASA


def test_hook_nao_reseta(tmp_path):
    c, _, _ = make(tmp_path, "false")
    assert c.post("/api/presence/reset", headers=H(HOOK)).status_code == 403
