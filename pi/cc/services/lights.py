"""Luzes REAIS, com resultado VERIFICADO: Tuya local (tinytuya), Smart Life/Tuya nuvem, SmartThings e HTTP genérico.

Regra: um comando só vira "ok" quando o estado foi RELIDO do aparelho e bate com o pedido (`confirmado: true`).
Se o aparelho não permite leitura (HTTP sem status_url), o resultado vem como `confirmado: false` — nunca como sucesso presumido.
Cadastro em data/lights.json (pode conter local_key/segredos: fica fora do Git). Veja lights.example.json.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Optional
from urllib.parse import quote

import requests

log = logging.getLogger("cc.lights")
CFG_WAIT = "AGUARDANDO CONFIGURAÇÃO"
DRIVERS = ("tuya_local", "tuya_cloud", "smartthings", "http")

# código -> (status HTTP da nossa API, texto curto)
CODES = {
    "nao_configurado": (503, "não configurado"), "luz_desconhecida": (404, "luz não cadastrada"),
    "timeout": (504, "tempo esgotado"), "auth": (502, "credencial recusada"), "offline": (502, "aparelho offline"),
    "ip_inalcancavel": (502, "IP inalcançável"), "biblioteca": (503, "biblioteca ausente"), "protocolo": (502, "resposta inesperada"),
    "nao_confirmado": (502, "estado não confirmado"), "invalido": (400, "pedido inválido"),
}


class LightError(Exception):
    def __init__(self, code: str, msg: str):
        super().__init__(msg)
        self.code, self.msg = code, msg

    def as_dict(self) -> dict:
        return {"codigo": self.code, "mensagem": self.msg}


def _http(method: str, url: str, **kw):
    """requests com erros traduzidos para LightError (mensagens úteis, nunca o token)."""
    try:
        return requests.request(method, url, timeout=kw.pop("timeout", 4), **kw)
    except requests.Timeout as e:
        raise LightError("timeout", "sem resposta em 4 s (rede lenta ou serviço fora do ar)") from e
    except requests.ConnectionError as e:
        raise LightError("ip_inalcancavel", f"não consegui conectar em {url.split('?')[0]} ({type(e).__name__}); confira IP/URL") from e
    except requests.RequestException as e:
        raise LightError("protocolo", f"falha HTTP: {type(e).__name__}") from e


def _dig(obj, path: str):
    for part in path.split("."):
        if isinstance(obj, dict) and part in obj:
            obj = obj[part]
        else:
            return None
    return obj


# ====================================================================== drivers
class TuyaLocal:
    def __init__(self, cfg):
        self.cfg = cfg
        self._devs: dict = {}

    def _dev(self, m: dict):
        key = (m["id"], m["ip"], m["key"], m["version"])
        if key not in self._devs:
            try:
                import tinytuya                                       # import tardio: a Pi sem tinytuya ainda sobe
            except ImportError as e:
                raise LightError("biblioteca", "tinytuya não instalado (pip install tinytuya)") from e
            cls = tinytuya.BulbDevice if m["kind"] == "bulb" else tinytuya.OutletDevice
            d = cls(m["id"], m["ip"], m["key"], version=m["version"])
            d.set_socketTimeout(2)
            d.set_socketRetryLimit(1)
            d.set_socketPersistent(False)
            self._devs[key] = d
        return self._devs[key]

    @staticmethod
    def _raise_from(resp) -> None:
        if not isinstance(resp, dict):
            raise LightError("offline", "sem resposta do aparelho (desligado, IP errado ou outra sub-rede)")
        if "Error" in resp or "Err" in resp:
            err = str(resp.get("Error") or resp.get("Err"))
            low = err.lower()
            if "timeout" in low or "timed out" in low:
                raise LightError("timeout", f"timeout falando com o aparelho: {err[:80]}")
            if "key" in low or "decrypt" in low or "payload" in low or "check device key" in low:
                raise LightError("auth", f"local_key/versão recusada pelo aparelho: {err[:80]}")
            if "network" in low or "unreach" in low or "connect" in low or "route" in low:
                raise LightError("ip_inalcancavel", f"IP inalcançável: {err[:80]}")
            raise LightError("offline", f"aparelho respondeu erro: {err[:80]}")

    def read(self, m: dict) -> dict:
        d = self._dev(m)
        try:
            st = d.status()
        except Exception as e:                                        # noqa: BLE001  (a lib lança de tudo)
            raise LightError("offline", f"falha ao ler o aparelho: {type(e).__name__}") from e
        self._raise_from(st)
        if "dps" not in st:
            raise LightError("protocolo", "resposta sem 'dps' (versão do protocolo errada? tente 3.4 ou 3.5)")
        dps = st["dps"]
        on = dps.get("20", dps.get("1"))
        if not isinstance(on, bool):
            raise LightError("protocolo", "não encontrei o interruptor (DP 20/1) na resposta")
        out = {"on": on}
        if m["kind"] == "bulb":                                      # DP 22: 10..1000 (lâmpadas v2) · DP 3: 25..255 (v1)
            if isinstance(dps.get("22"), int):
                out["brilho"] = max(1, min(100, round(dps["22"] / 10)))
            elif isinstance(dps.get("3"), int):
                out["brilho"] = max(1, min(100, round(dps["3"] / 2.55)))
        return out

    def write(self, m: dict, on: bool) -> None:
        d = self._dev(m)
        try:
            resp = d.turn_on() if on else d.turn_off()
        except Exception as e:                                        # noqa: BLE001
            raise LightError("offline", f"falha ao enviar: {type(e).__name__}") from e
        if resp is not None:                                          # None = sem eco; a releitura decide
            self._raise_from(resp)

    def brightness(self, m: dict, pct: int) -> None:
        d = self._dev(m)
        try:
            d.turn_on()
            resp = d.set_brightness_percentage(pct)
        except Exception as e:                                        # noqa: BLE001
            raise LightError("offline", f"falha ao enviar: {type(e).__name__}") from e
        if resp is not None:
            self._raise_from(resp)


class TuyaCloud:
    """Smart Life / Tuya OpenAPI (nuvem). Exige CC_TUYA_ID e CC_TUYA_SECRET (projeto em iot.tuya.com ligado ao app)."""
    SWITCH_CODES = ("switch_led", "switch_1", "switch", "led_switch", "switch_2")

    def __init__(self, cfg):
        self.cfg = cfg
        self._tok, self._exp = "", 0.0
        self._lock = threading.Lock()
        self._codes: dict = {}

    def _call(self, method: str, path: str, query=None, body=None, use_token=True) -> dict:
        c = self.cfg
        if not (c.tuya_id and c.tuya_secret):
            raise LightError("nao_configurado", "defina CC_TUYA_ID e CC_TUYA_SECRET no .env")
        qs = "&".join(f"{k}={quote(str(v), safe=',')}" for k, v in sorted((query or {}).items()))
        path_qs = path + (("?" + qs) if qs else "")
        data = json.dumps(body, separators=(",", ":")).encode() if body is not None else b""
        token = self._token() if use_token else ""
        t, nonce = str(int(time.time() * 1000)), uuid.uuid4().hex
        sts = "\n".join([method, hashlib.sha256(data).hexdigest(), "", path_qs])
        sign = hmac.new(c.tuya_secret.encode(), (c.tuya_id + token + t + nonce + sts).encode(), hashlib.sha256).hexdigest().upper()
        headers = {"client_id": c.tuya_id, "sign": sign, "t": t, "sign_method": "HMAC-SHA256", "nonce": nonce, "Content-Type": "application/json"}
        if token:
            headers["access_token"] = token
        r = _http(method, c.tuya_url + path_qs, data=data or None, headers=headers)
        try:
            return r.json()
        except ValueError as e:
            raise LightError("protocolo", f"Tuya respondeu HTTP {r.status_code} sem JSON") from e

    def _token(self) -> str:
        with self._lock:
            if self._tok and time.time() < self._exp - 60:
                return self._tok
            res = self._call("GET", "/v1.0/token", {"grant_type": 1}, use_token=False)
            if not res.get("success"):
                raise LightError("auth", f"token Tuya recusado: {res.get('msg') or res.get('code')} (confira ID/Secret/região)")
            r = res["result"]
            self._tok, self._exp = r["access_token"], time.time() + int(r.get("expire_time", 7200))
            return self._tok

    def _ok(self, method, path, **kw):
        res = self._call(method, path, **kw)
        if not res.get("success") and res.get("code") in (1010, 1011):   # token expirado: renova 1x
            self._tok = ""
            res = self._call(method, path, **kw)
        if not res.get("success"):
            code = res.get("code")
            kind = "auth" if code in (1004, 1010, 1011, 1106) else ("offline" if code in (2008, 1109) else "protocolo")
            raise LightError(kind, f"Tuya: {res.get('msg') or 'erro'} (código {code})")
        return res.get("result")

    def read(self, m: dict) -> dict:
        res = self._ok("GET", f"/v1.0/devices/{m['id']}")
        if not isinstance(res, dict):
            raise LightError("protocolo", "Tuya devolveu formato inesperado")
        if not res.get("online"):
            raise LightError("offline", "a nuvem Tuya vê o aparelho offline (Wi-Fi/energia)")
        have = {s.get("code"): s.get("value") for s in res.get("status") or []}
        for code in self.SWITCH_CODES:
            if isinstance(have.get(code), bool):
                self._codes[m["id"]] = code
                out = {"on": have[code]}
                for bc in ("bright_value_v2", "bright_value"):
                    if isinstance(have.get(bc), int):
                        out["brilho"] = max(1, min(100, round(have[bc] / (10 if bc.endswith("v2") else 2.55))))
                        break
                return out
        raise LightError("protocolo", "este aparelho não expõe um interruptor liga/desliga")

    def write(self, m: dict, on: bool) -> None:
        code = self._codes.get(m["id"])
        if not code:
            self.read(m)
            code = self._codes[m["id"]]
        self._ok("POST", f"/v1.0/devices/{m['id']}/commands", body={"commands": [{"code": code, "value": bool(on)}]})

    def brightness(self, m: dict, pct: int) -> None:
        self.write(m, True)
        self._ok("POST", f"/v1.0/devices/{m['id']}/commands", body={"commands": [{"code": "bright_value_v2", "value": max(10, pct * 10)}]})


class SmartThings:
    """Token pessoal (PAT) em CC_SMARTTHINGS_TOKEN; `id` da luz = deviceId do SmartThings."""

    def __init__(self, cfg):
        self.cfg = cfg

    def _req(self, method: str, path: str, **kw):
        if not self.cfg.smartthings_token:
            raise LightError("nao_configurado", "defina CC_SMARTTHINGS_TOKEN no .env")
        r = _http(method, self.cfg.smartthings_url + path, headers={"Authorization": f"Bearer {self.cfg.smartthings_token}"}, **kw)
        if r.status_code in (401, 403):
            raise LightError("auth", f"SmartThings recusou o token (HTTP {r.status_code}); gere outro PAT com escopo de dispositivos")
        if r.status_code == 404:
            raise LightError("offline", "deviceId não encontrado no SmartThings")
        if r.status_code == 408 or r.status_code == 504:
            raise LightError("offline", "SmartThings não alcançou o aparelho (offline)")
        if not r.ok:
            raise LightError("protocolo", f"SmartThings respondeu HTTP {r.status_code}")
        return r

    def read(self, m: dict) -> dict:
        j = self._req("GET", f"/devices/{m['id']}/status").json()
        main = ((j.get("components") or {}).get("main") or {})
        v = _dig(main, "switch.switch.value")
        if v not in ("on", "off"):
            raise LightError("protocolo", "dispositivo sem capability 'switch'")
        out = {"on": v == "on"}
        lvl = _dig(main, "switchLevel.level.value")
        if isinstance(lvl, (int, float)) and not isinstance(lvl, bool):
            out["brilho"] = max(1, min(100, round(lvl)))
        return out

    def _cmd(self, m: dict, capability: str, command: str, args=None) -> None:
        cmd = {"component": "main", "capability": capability, "command": command}
        if args is not None:
            cmd["arguments"] = args
        self._req("POST", f"/devices/{m['id']}/commands", json={"commands": [cmd]})

    def write(self, m: dict, on: bool) -> None:
        self._cmd(m, "switch", "on" if on else "off")

    def brightness(self, m: dict, pct: int) -> None:
        self._cmd(m, "switch", "on")
        self._cmd(m, "switchLevel", "setLevel", [pct])


class Http:
    """Qualquer URL: on_url/off_url (+ method). Leitura opcional via status_url + status_path (+ on_value)."""

    def __init__(self, cfg):
        self.cfg = cfg

    def read(self, m: dict) -> dict:
        if not m.get("status_url"):
            raise LightError("protocolo", "sem status_url: não dá para confirmar o estado")
        r = _http("GET", m["status_url"])
        if not r.ok:
            raise LightError("offline", f"status_url respondeu HTTP {r.status_code}")
        if m.get("status_path"):
            try:
                val = _dig(r.json(), m["status_path"])
            except ValueError as e:
                raise LightError("protocolo", "status_url não devolveu JSON") from e
        else:
            val = r.text.strip()
        if val is None:
            raise LightError("protocolo", f"campo '{m.get('status_path')}' ausente na resposta")
        on_value = m.get("on_value", True)
        return {"on": val == on_value or str(val).lower() == str(on_value).lower()}

    def write(self, m: dict, on: bool) -> None:
        url = m.get("on_url") if on else m.get("off_url")
        if not url:
            raise LightError("invalido", f"luz sem {'on_url' if on else 'off_url'} no lights.json")
        r = _http(m.get("method", "POST"), url)
        if not r.ok:
            raise LightError("offline", f"{'on_url' if on else 'off_url'} respondeu HTTP {r.status_code}")

    def brightness(self, m: dict, pct: int) -> None:
        raise LightError("invalido", "brilho não é suportado pelo driver http")


# ====================================================================== serviço
class Lights:
    def __init__(self, cfg):
        self.cfg = cfg
        self._locks: dict = {}
        self._meta: list = []
        self._problems: list = []
        self._mtime = None
        self.drivers = {"tuya_local": TuyaLocal(cfg), "tuya_cloud": TuyaCloud(cfg), "smartthings": SmartThings(cfg), "http": Http(cfg)}

    # ------------------------------------------------------------ cadastro
    def load(self) -> list:
        """Relê o lights.json se mudou (editar o arquivo não exige reiniciar)."""
        try:
            mt = self.cfg.lights_file.stat().st_mtime
            if mt == self._mtime and self._meta:
                return self._meta
            raw = json.loads(self.cfg.lights_file.read_text(encoding="utf-8"))
        except OSError:
            self._meta, self._problems, self._mtime = [], [], None
            return []
        except ValueError as e:
            self._meta, self._mtime = [], None
            self._problems = [{"id": None, "motivo": f"{self.cfg.lights_file.name} não é JSON válido: {e}"}]
            log.warning("lights.json inválido: %s", e)
            return []
        meta, problems = [], []
        for n, it in enumerate(raw if isinstance(raw, list) else []):
            m, why = self._normalize(it)
            if m:
                meta.append(m)
                self._locks.setdefault(m["id"], threading.Lock())
            else:
                problems.append({"id": (it or {}).get("id") if isinstance(it, dict) else None, "motivo": f"item {n + 1}: {why}"})
        self._meta, self._problems, self._mtime = meta, problems, mt
        return meta

    @staticmethod
    def _normalize(it) -> tuple:
        if not isinstance(it, dict):
            return None, "não é um objeto"
        s = lambda k: it.get(k) if isinstance(it.get(k), str) and it.get(k).strip() else None   # noqa: E731
        if not s("id") or not s("name"):
            return None, "faltam 'id' e/ou 'name'"
        driver = s("driver") or "tuya_local"
        if driver not in DRIVERS:
            return None, f"driver '{driver}' inválido (use {', '.join(DRIVERS)})"
        m = {"id": it["id"].strip(), "name": it["name"].strip()[:40], "driver": driver,
             "kind": "switch" if it.get("kind") == "switch" else "bulb"}
        if driver == "tuya_local":
            if not s("ip") or not s("key"):
                return None, "tuya_local precisa de 'ip' e 'key' (local_key)"
            try:
                version = float(it.get("version", 3.3))
            except (TypeError, ValueError):
                return None, "'version' deve ser número (3.1, 3.3, 3.4 ou 3.5)"
            m.update(ip=it["ip"].strip(), key=it["key"], version=version)
        elif driver == "http":
            if not s("on_url") or not s("off_url"):
                return None, "http precisa de 'on_url' e 'off_url'"
            m.update(on_url=it["on_url"], off_url=it["off_url"], method=str(it.get("method", "POST")).upper(),
                     status_url=s("status_url"), status_path=s("status_path"), on_value=it.get("on_value", True))
            if m["method"] not in ("GET", "POST", "PUT"):
                return None, "'method' deve ser GET, POST ou PUT"
        return m, None

    def _by_id(self, lid: str) -> Optional[dict]:
        self.load()
        return next((m for m in self._meta if m["id"] == lid), None)

    # ------------------------------------------------------------ leitura
    def _read(self, m: dict) -> dict:
        with self._locks[m["id"]]:
            return self.drivers[m["driver"]].read(m)

    def _status_one(self, m: dict) -> dict:
        base = {"id": m["id"], "name": m["name"], "kind": m["kind"], "driver": m["driver"]}
        t0 = time.perf_counter()
        try:
            st = self._read(m)
        except LightError as e:
            return {**base, "estado": "OFFLINE", "erro": e.as_dict(), "motivo": e.msg}
        return {**base, "estado": "ON" if st["on"] else "OFF", "ms": round((time.perf_counter() - t0) * 1000), **({"brilho": st["brilho"]} if "brilho" in st else {})}

    def status(self) -> dict:
        meta = self.load()
        if not meta:
            motivo = (self._problems[0]["motivo"] if self._problems else
                      f"crie {self.cfg.lights_file.name} (veja lights.example.json)")
            return {"estado": CFG_WAIT, "luzes": [], "motivo": motivo, "problemas": self._problems}
        with ThreadPoolExecutor(max_workers=4) as ex:
            return {"estado": "OK", "luzes": list(ex.map(self._status_one, meta)), "problemas": self._problems}

    # ------------------------------------------------------------ escrita com verificação
    def _apply(self, m: dict, want: Optional[bool]) -> dict:
        """Envia o comando e RELÊ o estado até bater (ou estourar CC_LIGHTS_VERIFY_S). Devolve o resultado real."""
        res = {"id": m["id"], "name": m["name"], "driver": m["driver"]}
        t0 = time.perf_counter()
        try:
            with self._locks[m["id"]]:
                drv = self.drivers[m["driver"]]
                if want is None:                                      # alternar: decide pelo estado REAL lido agora
                    want = not drv.read(m)["on"]
                drv.write(m, want)
                confirmed, final = self._verify(drv, m, want)
        except LightError as e:
            log.warning("luz '%s' (%s): %s [%s]", m["name"], m["driver"], e.msg, e.code)
            return {**res, "ok": False, "confirmado": False, "erro": e.as_dict(), "ms": round((time.perf_counter() - t0) * 1000)}
        ms = round((time.perf_counter() - t0) * 1000)
        if confirmed is False:
            err = LightError("nao_confirmado", f"comando enviado, mas o aparelho continua {'ligado' if final else 'desligado'}")
            log.warning("luz '%s': %s", m["name"], err.msg)
            return {**res, "ok": False, "confirmado": False, "estado": "ON" if final else "OFF", "erro": err.as_dict(), "ms": ms}
        log.info("luz '%s' %s%s (%d ms)", m["name"], "ligada" if want else "desligada", "" if confirmed else " [sem confirmação possível]", ms)
        return {**res, "ok": True, "confirmado": bool(confirmed), "estado": "ON" if want else "OFF", "ms": ms,
                "detalhe": ("ligada" if want else "desligada") + ("" if confirmed else " (enviado; este driver não permite confirmar)")}

    def _verify(self, drv, m: dict, want: bool) -> tuple:
        """(True, estado) confirmado · (False, estado) divergiu · (None, None) driver não lê."""
        deadline = time.monotonic() + self.cfg.lights_verify_s
        last = None
        while True:
            try:
                last = drv.read(m)["on"]
            except LightError as e:
                if e.code == "protocolo" and not m.get("status_url") and m["driver"] == "http":
                    return None, None
                if time.monotonic() >= deadline:
                    raise
            else:
                if last == want:
                    return True, last
            if time.monotonic() >= deadline:
                return False, last
            time.sleep(0.4)

    def toggle(self, lid, on: "bool | None" = None) -> dict:
        """lid = id | 'all'. on=None inverte o estado atual (lido de verdade). Resultado por luz em `resultados`."""
        meta = self.load()
        if not meta:
            return {"ok": False, "estado": CFG_WAIT, "detalhe": "nenhuma luz cadastrada", "erro": {"codigo": "nao_configurado", "mensagem": self.status()["motivo"]}}
        targets = meta if lid in (None, "", "all") else [m for m in meta if m["id"] == lid]
        if not targets:
            return {"ok": False, "detalhe": "luz não cadastrada", "erro": {"codigo": "luz_desconhecida", "mensagem": f"id '{lid}' não existe no lights.json"}}
        with ThreadPoolExecutor(max_workers=4) as ex:
            res = list(ex.map(lambda m: self._apply(m, on), targets))
        okn = sum(r["ok"] for r in res)
        first_err = next((r["erro"] for r in res if not r["ok"]), None)
        return {"ok": okn == len(res), "resultados": res, "detalhe": f"{okn}/{len(res)} luzes confirmadas" if okn == len(res) else
                f"{okn}/{len(res)} luzes atualizadas — {first_err['mensagem']}", **({"erro": first_err} if first_err else {})}

    def set_brightness(self, lid: str, pct) -> dict:
        m = self._by_id(lid)
        if not m:
            return {"ok": False, "detalhe": "luz não cadastrada", "erro": {"codigo": "luz_desconhecida", "mensagem": f"id '{lid}' não existe"}}
        if m["kind"] != "bulb" or not isinstance(pct, int) or isinstance(pct, bool) or not 1 <= pct <= 100:
            return {"ok": False, "detalhe": "brilho 1..100 só para lâmpadas", "erro": {"codigo": "invalido", "mensagem": "brilho 1..100 só para lâmpadas"}}
        t0 = time.perf_counter()
        try:
            with self._locks[m["id"]]:
                self.drivers[m["driver"]].brightness(m, pct)
                time.sleep(0.3)
                st = self.drivers[m["driver"]].read(m)
        except LightError as e:
            return {"ok": False, "detalhe": e.msg, "erro": e.as_dict()}
        got = st.get("brilho")
        ok = got is None or abs(got - pct) <= 3
        return {"ok": ok, "confirmado": got is not None, "brilho": got, "ms": round((time.perf_counter() - t0) * 1000),
                "detalhe": f"brilho {got if got is not None else pct}%" if ok else f"pedi {pct}% mas o aparelho está em {got}%",
                **({} if ok else {"erro": {"codigo": "nao_confirmado", "mensagem": f"aparelho em {got}%"}})}

    # ------------------------------------------------------------ diagnóstico
    def test(self, lid: Optional[str] = None) -> dict:
        """Testa a conexão SEM acionar nada: lê o estado de cada luz e devolve latência e erro exato."""
        meta = self.load()
        if not meta:
            motivo = self._problems[0]["motivo"] if self._problems else f"crie {self.cfg.lights_file.name}"
            return {"status": "unconfigured", "erro": motivo, "luzes": [], "problemas": self._problems}
        targets = [m for m in meta if lid in (None, "", "all", m["id"])]
        if not targets:
            return {"status": "error", "erro": f"luz '{lid}' não existe", "codigo": "luz_desconhecida", "luzes": []}

        def one(m):
            t0 = time.perf_counter()
            try:
                st = self._read(m)
                return {"id": m["id"], "name": m["name"], "driver": m["driver"], "status": "ok", "estado": "ON" if st["on"] else "OFF",
                        "latencia_ms": round((time.perf_counter() - t0) * 1000), "erro": None}
            except LightError as e:
                st = "unconfigured" if e.code == "nao_configurado" else "error"
                return {"id": m["id"], "name": m["name"], "driver": m["driver"], "status": st, "latencia_ms": round((time.perf_counter() - t0) * 1000),
                        "erro": e.msg, "codigo": e.code}
        with ThreadPoolExecutor(max_workers=4) as ex:
            rows = list(ex.map(one, targets))
        bad = [r for r in rows if r["status"] != "ok"]
        lat = [r["latencia_ms"] for r in rows if r["status"] == "ok"]
        return {"status": "ok" if not bad else ("unconfigured" if all(r["status"] == "unconfigured" for r in bad) else "error"),
                "latencia_ms": round(sum(lat) / len(lat)) if lat else None,
                "erro": None if not bad else "; ".join(f"{r['name']}: {r['erro']}" for r in bad), "luzes": rows, "problemas": self._problems}


def http_status(res: dict) -> int:
    """Status HTTP para um resultado de toggle/set/test: 200 se ok; senão o do primeiro erro (503/404/504/502/400)."""
    if res.get("ok"):
        return 200
    code = (res.get("erro") or {}).get("codigo")
    return CODES.get(code, (502, ""))[0]
