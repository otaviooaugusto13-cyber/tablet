import time

from cc.services import presence as P
from test_pi import API, HOOK, H, create_app


def make(tmp_path, door="true", **env):
    app = create_app({"CC_API_TOKEN": API, "CC_HOOK_TOKEN": HOOK, "CC_DATA_DIR": str(tmp_path), "CC_SERVE_WEB": "0",
                      "USE_DOOR_SENSOR": door, **env}, start_background=False)
    p, fired = app.extensions["cc"].presence, []
    p.on_arrive = lambda: fired.append(1) or {"alexa": {"enviado": False, "motivo": "AGUARDANDO CONFIGURAÇÃO"}}
    return app.test_client(), p, fired


def test_wifi_puro_uma_vez_e_observabilidade(tmp_path):
    _, p, fired = make(tmp_path, "false")
    p.away(); p.wifi("connected"); p.wifi("connected"); p.door(); time.sleep(.1)
    s = p.status()
    assert fired == [1] and s["gatilho"] == "wifi_connect" and s["ultimo_evento"]["trigger"] == "door_open"
    assert s["chegada"]["etapas"][-1]["pulado"] and not s["alexa_configurada"]


def test_porta_antes_do_wifi_e_pulsos(tmp_path):
    _, p, fired = make(tmp_path)
    p.away(); p.door(); p.wifi("connected"); p.door(); p.door(); time.sleep(.1)
    assert fired == [1]


def test_porta_antiga_nao_vale(tmp_path):
    _, p, fired = make(tmp_path)
    p.away(); p.door(); p.d["door_at"] -= 100
    assert p.wifi("connected")["estado"] == P.AGUARDANDO_PORTA and not fired


def test_ausencia_persiste(tmp_path):
    _, p, _ = make(tmp_path)
    p.wifi("disconnected"); p._absence_expired(p.d["wifi_lost_at"])
    assert p.status()["gatilho"] == "timeout"
    assert make(tmp_path)[1].status()["estado"] == P.AUSENTE


def test_em_casa_preso(tmp_path, monkeypatch):
    _, p, _ = make(tmp_path)
    monkeypatch.setattr(p, "_phone_present", lambda: False)
    monkeypatch.setattr(p, "_watch", lambda: None)
    p._watch_tick()
    assert p.status()["estado"] == P.EM_CASA          # nunca visto: não conclui nada
    p.d["seen_at"] = p.d["desde"] = time.time() - 3600
    p._watch_tick()
    assert p.status()["estado"] == P.AUSENTE


def test_escopo_hook(tmp_path):
    c, _, _ = make(tmp_path)
    assert c.post("/api/presence/away", headers=H(HOOK)).status_code == 200
    assert c.get("/api/presence/door-state", headers=H(HOOK)).data == b"off"
    for r in ("reset", "test"):
        assert c.post(f"/api/presence/{r}", headers=H(HOOK)).status_code == 403
