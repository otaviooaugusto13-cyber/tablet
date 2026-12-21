"""Lâmpadas/LEDs Tuya/Smart Life 100% LOCAIS (tinytuya, LAN). Cadastro em data/lights.json (contém local_key: fica fora do Git)."""
from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor

CFG_WAIT = "AGUARDANDO CONFIGURAÇÃO"


class Lights:
    def __init__(self, cfg):
        self.cfg = cfg
        self._devs: dict = {}
        self._locks: dict = {}
        self._meta: list = []

    # ------------------------------------------------------------ cadastro
    def load(self) -> list:
        try:
            raw = json.loads(self.cfg.lights_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._meta = []
            return []
        meta = []
        for it in raw if isinstance(raw, list) else []:
            if isinstance(it, dict) and all(isinstance(it.get(k), str) and it[k] for k in ("id", "name", "ip", "key")):
                meta.append({"id": it["id"], "name": it["name"][:40], "ip": it["ip"], "key": it["key"],
                             "version": float(it.get("version", 3.3)), "kind": it.get("kind", "bulb") if it.get("kind") in ("bulb", "switch") else "bulb"})
        self._meta = meta
        for m in meta:
            self._locks.setdefault(m["id"], threading.Lock())
        return meta

    def _meta_by_id(self, lid: str):
        if not self._meta:
            self.load()
        return next((m for m in self._meta if m["id"] == lid), None)

    def _dev(self, m: dict):
        if m["id"] not in self._devs:
            import tinytuya                                       # import tardio: Pi sem tinytuya ainda sobe
            cls = tinytuya.BulbDevice if m["kind"] == "bulb" else tinytuya.OutletDevice
            d = cls(m["id"], m["ip"], m["key"], version=m["version"])
            d.set_socketTimeout(2)
            d.set_socketRetryLimit(1)
            d.set_socketPersistent(False)
            self._devs[m["id"]] = d
        return self._devs[m["id"]]

    # ------------------------------------------------------------ leitura / escrita
    def _status_one(self, m: dict) -> dict:
        base = {"id": m["id"], "name": m["name"], "kind": m["kind"]}
        try:
            with self._locks[m["id"]]:
                st = self._dev(m).status()
        except ImportError:
            return {**base, "estado": "OFFLINE", "motivo": "tinytuya não instalado"}
        except Exception as e:                                    # noqa: BLE001  (lib de terceiros lança de tudo)
            return {**base, "estado": "OFFLINE", "motivo": type(e).__name__}
        if not isinstance(st, dict) or "dps" not in st:
            return {**base, "estado": "OFFLINE", "motivo": str((st or {}).get("Error", "sem resposta"))[:80]}
        dps = st["dps"]
        on = dps.get("20", dps.get("1"))
        res = {**base, "estado": "ON" if on else "OFF"}
        if m["kind"] == "bulb":                                  # DP 22: 10..1000 (lâmpadas v2) · DP 3: 25..255 (v1)
            if isinstance(dps.get("22"), int):
                res["brilho"] = max(1, min(100, round(dps["22"] / 10)))
            elif isinstance(dps.get("3"), int):
                res["brilho"] = max(1, min(100, round(dps["3"] / 2.55)))
        return res

    def status(self) -> dict:
        meta = self.load()
        if not meta:
            return {"estado": CFG_WAIT, "luzes": [], "motivo": f"crie {self.cfg.lights_file.name} (veja lights.example.json)"}
        with ThreadPoolExecutor(max_workers=4) as ex:
            return {"estado": "OK", "luzes": list(ex.map(self._status_one, meta))}

    def _switch(self, m: dict, on: bool) -> dict:
        try:
            with self._locks[m["id"]]:
                d = self._dev(m)
                r = d.turn_on() if on else d.turn_off()
        except ImportError:
            return {"id": m["id"], "ok": False, "detalhe": "tinytuya não instalado"}
        except Exception as e:                                    # noqa: BLE001
            return {"id": m["id"], "ok": False, "detalhe": type(e).__name__}
        err = isinstance(r, dict) and r.get("Error")
        return {"id": m["id"], "name": m["name"], "ok": not err, "detalhe": str(err)[:80] if err else ("ligada" if on else "desligada")}

    def toggle(self, lid, on: "bool | None" = None) -> dict:
        """lid = id | 'all'. on=None inverte o estado atual (lido de verdade)."""
        meta = self.load()
        if not meta:
            return {"ok": False, "estado": CFG_WAIT, "detalhe": "nenhuma luz cadastrada"}
        targets = meta if lid in (None, "", "all") else [m for m in meta if m["id"] == lid]
        if not targets:
            return {"ok": False, "detalhe": "luz não cadastrada"}
        def one(m):
            want = on
            if want is None:
                want = self._status_one(m).get("estado") != "ON"
            return self._switch(m, want)
        with ThreadPoolExecutor(max_workers=4) as ex:
            res = list(ex.map(one, targets))
        return {"ok": all(r["ok"] for r in res), "resultados": res, "detalhe": f"{sum(r['ok'] for r in res)}/{len(res)} luzes atualizadas"}

    def set_brightness(self, lid: str, pct: int) -> dict:
        m = self._meta_by_id(lid)
        if not m:
            return {"ok": False, "detalhe": "luz não cadastrada"}
        if m["kind"] != "bulb" or not isinstance(pct, int) or isinstance(pct, bool) or not 1 <= pct <= 100:
            return {"ok": False, "detalhe": "brilho 1..100 só para lâmpadas"}
        try:
            with self._locks[m["id"]]:
                d = self._dev(m)
                d.turn_on()
                r = d.set_brightness_percentage(pct)
        except Exception as e:                                    # noqa: BLE001
            return {"ok": False, "detalhe": type(e).__name__}
        err = isinstance(r, dict) and r.get("Error")
        return {"ok": not err, "detalhe": str(err)[:80] if err else f"brilho {pct}%"}
