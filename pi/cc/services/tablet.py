"""Tela do Galaxy Tab A9 via ADB Wi-Fi. Comandos fixos; o cliente só escolhe on/off/lock."""
from __future__ import annotations

import threading

from . import netutil

CFG_WAIT = "AGUARDANDO CONFIGURAÇÃO"
KEY_POWER, KEY_SLEEP, KEY_WAKEUP = 26, 223, 224


class Tablet:
    def __init__(self, cfg):
        self.cfg = cfg
        self._lock = threading.Lock()

    def _adb(self, *args, timeout: float = 8.0):
        return netutil.run([self.cfg.adb_bin, *args], timeout=timeout)

    def _connect(self):
        code, out = self._adb("connect", self.cfg.adb_target)
        low = out.lower()
        ok = code == 0 and ("connected" in low) and "cannot" not in low and "failed" not in low
        return ok, out

    def _awake(self) -> "bool | None":
        code, out = self._adb("-s", self.cfg.adb_target, "shell", "dumpsys", "power")
        if code != 0:
            return None
        for line in out.splitlines():
            if "mWakefulness=" in line:
                return "Awake" in line
        return None

    def screen(self, acao: str) -> dict:
        if not self.cfg.adb_target:
            return {"ok": False, "estado": CFG_WAIT, "detalhe": "defina CC_ADB_TARGET (ip:porta do ADB sem fio do tablet)"}
        if acao not in ("on", "off", "lock"):
            return {"ok": False, "detalhe": "acao deve ser on, off ou lock"}
        with self._lock:
            ok, out = self._connect()
            if not ok:
                return {"ok": False, "detalhe": f"ADB não conectou: {out[:160] or 'sem resposta'} "
                                                "(a porta do Depuração sem fio muda quando ela é religada; veja o README)"}
            t = self.cfg.adb_target
            if acao == "on":
                code, o = self._adb("-s", t, "shell", "input", "keyevent", str(KEY_WAKEUP))
            elif acao == "off":
                code, o = self._adb("-s", t, "shell", "input", "keyevent", str(KEY_SLEEP))
            else:                                                     # lock: tecla de energia só se a tela estiver acesa
                if self._awake() is False:
                    return {"ok": True, "detalhe": "a tela já estava apagada"}
                code, o = self._adb("-s", t, "shell", "input", "keyevent", str(KEY_POWER))
            return {"ok": code == 0, "detalhe": {"on": "tela acordada", "off": "tela apagada", "lock": "tela bloqueada"}[acao] if code == 0 else o[:160]}
