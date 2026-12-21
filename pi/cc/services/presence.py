"""Máquina de estados de presença: AUSENTE → AGUARDANDO_PORTA → EM_CASA.

Sem polling: só Timers de disparo único, um JSON gravado quando algo muda e um ping sob demanda.
O ping é apenas prova POSITIVA (o S24 em repouso pode não responder), nunca declara ausência sozinho.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time

from . import netutil

log = logging.getLogger("cc.presence")

AUSENTE, AGUARDANDO_PORTA, EM_CASA = "AUSENTE", "AGUARDANDO_PORTA", "EM_CASA"
DOOR_GRACE_S = 10


class Presence:
    def __init__(self, cfg, on_arrive):
        self.cfg = cfg
        self.on_arrive = on_arrive
        self.path = cfg.data_dir / "presence.json"
        self._lock = threading.RLock()
        self._timers: dict = {}
        self._door_pending = False
        # 1ª execução começa EM_CASA: instalar o recurso não deve disparar o briefing
        self.d = {"estado": EM_CASA, "desde": time.time(), "wifi": None, "wifi_lost_at": None, "window_until": None}
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            if saved.get("estado") in (AUSENTE, AGUARDANDO_PORTA, EM_CASA):
                self.d.update({k: saved[k] for k in self.d if k in saved})
        except (OSError, ValueError, AttributeError):
            pass
        self._rearm()

    # ------------------------------------------------------------ interno
    def _save(self) -> None:
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.d), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as e:
            log.warning("não consegui gravar o estado de presença: %s", e)

    def _timer(self, name: str, delay: float, fn, *args) -> None:
        self._cancel(name)
        t = threading.Timer(max(0.0, delay), fn, args)
        t.daemon = True
        self._timers[name] = t
        t.start()

    def _cancel(self, name: str) -> None:
        t = self._timers.pop(name, None)
        if t:
            t.cancel()

    def _rearm(self) -> None:
        lost, until = self.d["wifi_lost_at"], self.d["window_until"]
        if lost and self.d["estado"] != AUSENTE:
            self._timer("absence", lost + self.cfg.absence_timeout_s - time.time(), self._absence_expired, lost)
        if self.d["estado"] == AGUARDANDO_PORTA:
            self._timer("window", (until or 0) - time.time(), self._window_expired, until)

    def _set(self, estado: str, motivo: str) -> None:
        """Chamar sempre com o lock."""
        if estado != self.d["estado"]:
            log.info("presença: %s → %s (%s)", self.d["estado"], estado, motivo)
            self.d.update(estado=estado, desde=time.time())
        if estado != AGUARDANDO_PORTA:
            self.d["window_until"] = None
            self._cancel("window")
        self._save()

    def _phone_pings(self) -> bool:
        ip = self.cfg.phone_local_ip
        return bool(ip) and netutil.ping(ip)["ok"]

    def _run_arrival(self) -> None:
        try:
            self.on_arrive()
        except Exception:                                            # noqa: BLE001
            log.exception("falha na rotina de chegada")

    def _arrive(self, motivo: str) -> None:
        """Chamar com o lock: muda o estado ANTES de disparar, então só um evento consegue disparar."""
        self._set(EM_CASA, motivo)
        threading.Thread(target=self._run_arrival, daemon=True).start()   # o webhook responde na hora

    def _absence_expired(self, lost_at: float) -> None:
        alive = self._phone_pings()                                  # fora do lock: pode levar 1-2 s
        with self._lock:
            if self.d["wifi_lost_at"] != lost_at:                    # reconectou nesse meio tempo
                return
            self.d["wifi_lost_at"] = None
            if alive:
                self.d["wifi"] = "connected"
                self._save()
                log.info("presença: celular ainda responde ao ping; ausência cancelada")
                return
            self._set(AUSENTE, "sem Wi-Fi além do limite")

    def _window_expired(self, until: float) -> None:
        with self._lock:
            if self.d["estado"] == AGUARDANDO_PORTA and self.d["window_until"] == until:
                self._set(EM_CASA, "janela da porta expirou sem evento; sem briefing")

    def _door_check(self) -> None:
        time.sleep(DOOR_GRACE_S)
        alive = self._phone_pings()
        with self._lock:
            if not self._door_pending:                               # reset manual no meio da espera
                return
            self._door_pending = False
            # AGUARDANDO_PORTA: o Wi-Fi conectou DURANTE os 10 s, depois de a porta já ter aberto
            if self.d["estado"] != EM_CASA and (alive or self.d["wifi"] == "connected"):
                self.d.update(wifi="connected", wifi_lost_at=None)
                self._cancel("absence")
                self._arrive("porta aberta + celular na rede")

    # ------------------------------------------------------------ eventos
    def wifi(self, status: str) -> dict:
        with self._lock:
            if status == "disconnected":
                self.d["wifi"] = status
                # eventos repetidos não reiniciam a contagem
                if self.d["estado"] != AUSENTE and not self.d["wifi_lost_at"]:
                    self.d["wifi_lost_at"] = time.time()
                    self._rearm()
                self._save()
                return self.status(acao="ausencia_contando" if self.d["wifi_lost_at"] else "ignorado")
            self.d.update(wifi=status, wifi_lost_at=None)
            self._cancel("absence")
            if self.d["estado"] != AUSENTE:
                self._save()
                return self.status(acao="ignorado")
            if not self.cfg.use_door_sensor:
                self._arrive("Wi-Fi reconectou")
                return self.status(acao="chegada_disparada")
            until = self.d["window_until"] = time.time() + self.cfg.door_window_s
            self._set(AGUARDANDO_PORTA, "Wi-Fi reconectou")
            self._timer("window", self.cfg.door_window_s, self._window_expired, until)
            return self.status(acao="aguardando_porta")

    def door(self) -> dict:
        with self._lock:
            estado = self.d["estado"]
            if estado == AGUARDANDO_PORTA and time.time() <= (self.d["window_until"] or 0):
                self._arrive("porta aberta")
                return self.status(acao="chegada_disparada")
            if estado == AUSENTE:
                if not self._door_pending:
                    self._door_pending = True
                    threading.Thread(target=self._door_check, daemon=True).start()
                return self.status(acao="verificando_wifi")
            return self.status(acao="ignorado")

    def mark_home(self) -> None:
        """/rotina/cheguei chamada à mão: evita um segundo briefing logo depois."""
        with self._lock:
            self.d["wifi_lost_at"] = None
            self._door_pending = False
            self._cancel("absence")
            self._set(EM_CASA, "rotina manual")

    def reset(self) -> dict:
        with self._lock:
            self.d.update(wifi=None, wifi_lost_at=None)
            self._door_pending = False
            self._cancel("absence")
            self._set(AUSENTE, "reset manual")
            return self.status(acao="reset")

    def status(self, **extra) -> dict:
        with self._lock:
            lost = self.d["wifi_lost_at"]
            return {"ok": True, "estado": self.d["estado"], "desde": self.d["desde"], "wifi": self.d["wifi"],
                    "use_door_sensor": self.cfg.use_door_sensor,
                    "ausente_em": lost + self.cfg.absence_timeout_s if lost else None,
                    "janela_ate": self.d["window_until"], **extra}
