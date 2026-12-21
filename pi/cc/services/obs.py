"""Cliente mínimo do OBS WebSocket v5 (porta 4455). Conexão curta por operação: zero threads/estado permanente na Pi."""
from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
import uuid

CFG_WAIT = "AGUARDANDO CONFIGURAÇÃO"


class OBSError(Exception):
    pass


def _auth(password: str, salt: str, challenge: str) -> str:
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


class OBS:
    def __init__(self, cfg):
        self.cfg = cfg
        self._lock = threading.Lock()
        self._c = {"ts": 0.0, "v": None}

    @property
    def configured(self) -> bool:
        return bool(self.cfg.obs_host and self.cfg.obs_password)

    def _session(self, requests_: list) -> list:
        try:
            import websocket                                   # websocket-client (puro Python, leve)
        except ImportError as e:
            raise OBSError("pacote websocket-client não instalado (pip install -r requirements.txt)") from e
        c = self.cfg
        try:
            ws = websocket.create_connection(f"ws://{c.obs_host}:{c.obs_port}", timeout=3)
        except Exception as e:
            raise OBSError(f"OBS inacessível em {c.obs_host}:{c.obs_port} ({type(e).__name__})") from e
        try:
            hello = json.loads(ws.recv())["d"]
            ident = {"rpcVersion": 1, "eventSubscriptions": 0}
            if hello.get("authentication"):
                a = hello["authentication"]
                ident["authentication"] = _auth(c.obs_password, a["salt"], a["challenge"])
            ws.send(json.dumps({"op": 1, "d": ident}))
            reply = json.loads(ws.recv())
            if reply.get("op") != 2:
                raise OBSError("OBS recusou a identificação (senha do WebSocket incorreta?)")
            out = []
            for rtype, rdata in requests_:
                rid = uuid.uuid4().hex
                ws.send(json.dumps({"op": 6, "d": {"requestType": rtype, "requestId": rid, "requestData": rdata or {}}}))
                while True:
                    msg = json.loads(ws.recv())
                    if msg.get("op") == 7 and msg["d"].get("requestId") == rid:
                        break
                st = msg["d"]["requestStatus"]
                if not st.get("result"):
                    raise OBSError(f"{rtype}: {st.get('comment') or 'código ' + str(st.get('code'))}")
                out.append(msg["d"].get("responseData") or {})
            return out
        except OBSError:
            raise
        except Exception as e:
            raise OBSError(f"falha na conversa com o OBS ({type(e).__name__})") from e
        finally:
            try:
                ws.close()
            except Exception:
                pass

    def status(self, max_age: float = 4.0) -> dict:
        if not self.configured:
            return {"estado": CFG_WAIT, "motivo": "defina CC_OBS_PASSWORD (e CC_OBS_HOST/CC_PC_IP)"}
        with self._lock:
            if self._c["v"] and time.time() - self._c["ts"] < max_age:
                return self._c["v"]
            try:
                scenes, stream, rec = self._session([("GetSceneList", None), ("GetStreamStatus", None), ("GetRecordStatus", None)])
                try:
                    mute = self._session([("GetInputMute", {"inputName": self.cfg.obs_mic})])[0].get("inputMuted")
                    mic_err = None
                except OBSError as e:
                    mute, mic_err = None, str(e)
                v = {"estado": "ONLINE", "cena_atual": scenes.get("currentProgramSceneName"),
                     "cenas": [s["sceneName"] for s in sorted(scenes.get("scenes", []), key=lambda s: s.get("sceneIndex", 0), reverse=True)],
                     "no_ar": bool(stream.get("outputActive")), "gravando": bool(rec.get("outputActive")),
                     "mic_mudo": mute, "mic_input": self.cfg.obs_mic, "mic_erro": mic_err}
            except OBSError as e:
                v = {"estado": "OFFLINE", "motivo": str(e)}
            self._c.update(ts=time.time(), v=v)
            return v

    def set_scene(self, name: str) -> dict:
        st = self.status(max_age=30)
        if st.get("estado") != "ONLINE":
            return {"ok": False, "detalhe": st.get("motivo") or st.get("estado")}
        if name not in st["cenas"]:                              # só aceita cenas que o OBS realmente listou
            return {"ok": False, "detalhe": "cena inexistente no OBS"}
        try:
            self._session([("SetCurrentProgramScene", {"sceneName": name})])
        except OBSError as e:
            return {"ok": False, "detalhe": str(e)}
        self._c["ts"] = 0
        return {"ok": True, "detalhe": f"cena: {name}"}

    def set_mute(self, muted: "bool | None") -> dict:
        try:
            if muted is None:
                res = self._session([("ToggleInputMute", {"inputName": self.cfg.obs_mic})])[0]
                muted = res.get("inputMuted")
            else:
                self._session([("SetInputMute", {"inputName": self.cfg.obs_mic, "inputMuted": bool(muted)})])
        except OBSError as e:
            return {"ok": False, "detalhe": str(e)}
        self._c["ts"] = 0
        return {"ok": True, "mic_mudo": muted, "detalhe": "microfone mutado" if muted else "microfone ativo"}
