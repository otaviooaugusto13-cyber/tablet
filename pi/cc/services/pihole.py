"""Pi-hole v6 (API REST com sessão). Use uma *senha de aplicativo* (Settings → Web interface/API → Configure app password)."""
from __future__ import annotations

import threading
import time

import requests

CFG_WAIT = "AGUARDANDO CONFIGURAÇÃO"
BLOCKED = {"GRAVITY", "REGEX", "DENYLIST", "EXTERNAL_BLOCKED_IP", "EXTERNAL_BLOCKED_NULL", "EXTERNAL_BLOCKED_NXRA",
           "GRAVITY_CNAME", "REGEX_CNAME", "DENYLIST_CNAME", "SPECIAL_DOMAIN", "DBBUSY"}
PAUSE_S = 300


class PiHole:
    def __init__(self, cfg):
        self.cfg = cfg
        self.s = requests.Session()
        self._sid, self._exp = None, 0.0
        self._lock = threading.Lock()

    def _login(self) -> None:
        r = self.s.post(self.cfg.pihole_url + "/api/auth", json={"password": self.cfg.pihole_password}, timeout=5)
        r.raise_for_status()
        sess = r.json().get("session") or {}
        if not sess.get("valid") or not sess.get("sid"):
            raise PermissionError("senha do Pi-hole recusada")
        self._sid, self._exp = sess["sid"], time.time() + max(30, int(sess.get("validity") or 300) - 20)

    def _req(self, method: str, path: str, **kw):
        with self._lock:
            if not self._sid or time.time() > self._exp:
                self._login()
            for attempt in (1, 2):
                r = self.s.request(method, self.cfg.pihole_url + path, headers={"X-FTL-SID": self._sid}, timeout=6, **kw)
                if r.status_code == 401 and attempt == 1:
                    self._login()
                    continue
                return r

    def _guard(self):
        if not self.cfg.pihole_password:
            return {"estado": CFG_WAIT, "motivo": "defina CC_PIHOLE_PASSWORD (senha de aplicativo do Pi-hole v6)"}
        return None

    def status(self) -> dict:
        g = self._guard()
        if g:
            return g
        try:
            summ = self._req("GET", "/api/stats/summary")
            summ.raise_for_status()
            s = summ.json()
            blk = self._req("GET", "/api/dns/blocking")
            blk.raise_for_status()
            b = blk.json()
        except PermissionError as e:
            return {"estado": "OFFLINE", "motivo": str(e)}
        except (requests.RequestException, ValueError) as e:
            return {"estado": "OFFLINE", "motivo": f"Pi-hole inacessível em {self.cfg.pihole_url} ({type(e).__name__})"}
        q = s.get("queries") or {}
        return {"estado": "ONLINE", "bloqueio": b.get("blocking"), "pausa_restante_s": b.get("timer"),
                "consultas": q.get("total"), "bloqueadas": q.get("blocked"), "percent_bloqueado": round(q.get("percent_blocked") or 0, 1),
                "dominios_na_lista": (s.get("gravity") or {}).get("domains_being_blocked"),
                "clientes_ativos": (s.get("clients") or {}).get("active"), "janela": "24 h (resumo do Pi-hole)"}

    def pause(self, seconds: int = PAUSE_S) -> dict:
        return self._set_blocking(False, seconds)

    def resume(self) -> dict:
        return self._set_blocking(True, None)

    def _set_blocking(self, enabled: bool, timer) -> dict:
        g = self._guard()
        if g:
            return {"ok": False, **g}
        try:
            r = self._req("POST", "/api/dns/blocking", json={"blocking": enabled, "timer": timer})
        except (requests.RequestException, PermissionError, ValueError) as e:
            return {"ok": False, "detalhe": f"Pi-hole inacessível ({type(e).__name__})"}
        if r.ok:
            return {"ok": True, "detalhe": f"bloqueio pausado por {timer // 60} min" if not enabled else "bloqueio reativado"}
        return {"ok": False, "detalhe": f"Pi-hole respondeu HTTP {r.status_code}"}

    def blocked_tail(self, limit: int = 25) -> dict:
        g = self._guard()
        if g:
            return {**g, "itens": []}
        try:
            r = self._req("GET", "/api/queries", params={"length": 200})
            r.raise_for_status()
            qs = r.json().get("queries") or []
        except (requests.RequestException, PermissionError, ValueError) as e:
            return {"estado": "OFFLINE", "motivo": f"{type(e).__name__}", "itens": []}
        rows = [{"ts": q.get("time"), "dominio": str(q.get("domain", ""))[:120], "tipo": q.get("type"), "motivo": q.get("status")}
                for q in qs if q.get("status") in BLOCKED]
        rows.sort(key=lambda x: x["ts"] or 0, reverse=True)
        return {"estado": "ONLINE", "itens": rows[:limit]}
