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
        # 1ª execução começa EM_CASA: instalar o recurso não deve disparar o briefing
        self.d = {"estado": EM_CASA, "desde": time.time(), "wifi": None, "wifi_lost_at": None, "window_until": None,
                  "trigger": None, "last_event": None, "chegada": None, "door_at": None, "seen_at": None, "door_last": None}
        self._trig = "timeout"
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            if saved.get("estado") in (AUSENTE, AGUARDANDO_PORTA, EM_CASA):
                self.d.update({k: saved[k] for k in self.d if k in saved})
        except (OSError, ValueError, AttributeError):
            pass
        self._rearm()
        self._watch()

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
            self.d.update(estado=estado, desde=time.time(), trigger=self._trig)
        if estado != AGUARDANDO_PORTA:
            self.d["window_until"] = None
            self._cancel("window")
        self._save()

    def _phone_pings(self) -> bool:
        ip = self.cfg.phone_local_ip
        return bool(ip) and netutil.ping(ip)["ok"]

    def _event(self, trigger: str) -> None:
        self._trig = trigger
        self.d["last_event"] = {"trigger": trigger, "ts": time.time()}

    def record(self, res: dict) -> None:
        """Guarda o resultado REAL de cada etapa do protocolo."""
        passos = list((res.get("protocolo") or {}).get("passos") or [])
        a = res.get("alexa") or {}
        passos.append({"passo": "Briefing na Alexa", "ok": bool(a.get("enviado")),
                       "pulado": str(a.get("motivo", "")).startswith("AGUARDANDO"),
                       "detalhe": a.get("motivo") or ("aceito pelo Voice Monkey" if a.get("enviado") else "sem resultado")})
        with self._lock:
            self.d["chegada"] = {"ts": time.time(), "status": "concluida", "etapas": passos}
            self._save()

    def _run_arrival(self) -> None:
        with self._lock:
            self.d["chegada"] = {"ts": time.time(), "status": "executando", "etapas": []}
        try:
            res = self.on_arrive()
            self.record(res if isinstance(res, dict) else {})
        except Exception as e:                                       # noqa: BLE001
            log.exception("falha na rotina de chegada")
            with self._lock:
                self.d["chegada"] = {"ts": time.time(), "status": f"erro: {type(e).__name__}", "etapas": []}
                self._save()

    # ---- recuperação de EM_CASA preso: só age se a Pi já viu o celular neste IP
    def _watch(self) -> None:
        if self.cfg.phone_local_ip and self.cfg.stale_timeout_s:
            self._timer("watch", 180, self._watch_tick)

    def _phone_present(self) -> bool:
        if self._phone_pings():
            return True
        code, out = netutil.run(["ip", "neigh", "show", self.cfg.phone_local_ip], timeout=3)
        return code == 0 and any(s in out for s in ("REACHABLE", "DELAY"))   # Android em repouso responde ARP

    def _watch_tick(self) -> None:
        try:
            alive, now = self._phone_present(), time.time()
            with self._lock:
                if alive:
                    self.d["seen_at"] = now
                elif self.d["estado"] == EM_CASA and self.d["seen_at"] and \
                        now - max(self.d["seen_at"], self.d["desde"]) >= self.cfg.stale_timeout_s:
                    self._trig = "timeout"
                    self.d.update(wifi="disconnected", wifi_lost_at=None)
                    self._set(AUSENTE, "celular sumiu da rede (webhook de saída perdido)")
        finally:
            self._watch()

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
            self._trig = "timeout"
            if alive:
                self.d["wifi"] = "connected"
                self._save()
                log.info("presença: celular ainda responde ao ping; ausência cancelada")
                return
            self._set(AUSENTE, "sem Wi-Fi além do limite")

    def _window_expired(self, until: float) -> None:
        with self._lock:
            if self.d["estado"] == AGUARDANDO_PORTA and self.d["window_until"] == until:
                self._trig = "timeout"
                self._set(EM_CASA, "janela da porta expirou sem evento; sem briefing")

    def _door_check(self) -> None:
        alive = self._phone_pings()
        with self._lock:
            if self.d["estado"] == AUSENTE and self.d["door_at"] and alive:
                self._trig = "door_open"
                self.d.update(wifi="connected", wifi_lost_at=None, door_at=None)
                self._arrive("porta aberta + ping no celular")

    # ------------------------------------------------------------ eventos
    def reconfigure(self) -> None:
        """Chamado quando o Admin muda tempos: reaplica timers e a vigilância do celular sem reiniciar a Pi."""
        with self._lock:
            self._rearm()
            if self.cfg.phone_local_ip and self.cfg.stale_timeout_s:
                self._watch()
            else:
                self._cancel("watch")
        log.info("presença: tempos reaplicados (ausência %d min · sem ping %s · janela da porta %d min · buffer %d s)",
                 self.cfg.absence_timeout_s // 60, f"{self.cfg.stale_timeout_s // 60} min" if self.cfg.stale_timeout_s else "desligado",
                 self.cfg.door_window_s // 60, self.cfg.door_buffer_s)

    def wifi(self, status: str) -> dict:
        log.info("presença: webhook de Wi-Fi do celular = %s", status)
        with self._lock:
            if status == "disconnected":
                self._event("wifi_disconnect")
                self.d["wifi"] = status
                if self.d["estado"] != AUSENTE and not self.d["wifi_lost_at"]:
                    self.d["wifi_lost_at"] = time.time()     # repetições não reiniciam a contagem
                    self._rearm()
                self._save()
                return self.status(acao="ausencia_contando" if self.d["wifi_lost_at"] else "ignorado")
            self._event("wifi_connect")
            self.d.update(wifi=status, wifi_lost_at=None)
            self._cancel("absence")
            if self.d["estado"] != AUSENTE:
                self._save()
                return self.status(acao="ignorado")
            door_at, self.d["door_at"] = self.d["door_at"], None
            self._cancel("door")
            early = bool(door_at) and time.time() - door_at <= self.cfg.door_buffer_s
            if not self.cfg.use_door_sensor or early:        # porta abriu antes do webhook: não perde
                self._arrive("Wi-Fi reconectou" + (" logo após a porta" if early else ""))
                return self.status(acao="chegada_disparada")
            until = self.d["window_until"] = time.time() + self.cfg.door_window_s
            self._set(AGUARDANDO_PORTA, "Wi-Fi reconectou")
            self._timer("window", self.cfg.door_window_s, self._window_expired, until)
            return self.status(acao="aguardando_porta")

    def door(self) -> dict:
        """Pulso: cada chamada é uma abertura, não há estado 'ligado' para desfazer."""
        with self._lock:
            self._event("door_open")
            self.d["door_last"] = time.time()
            estado, acao = self.d["estado"], "ignorado"
            log.info("presença: pulso da porta recebido (estado atual %s)", estado)
            if estado == AGUARDANDO_PORTA and time.time() <= (self.d["window_until"] or 0):
                self._arrive("porta aberta")
                acao = "chegada_disparada"
            elif estado == AUSENTE:
                self.d["door_at"] = time.time()
                self._timer("door", min(DOOR_GRACE_S, self.cfg.door_buffer_s), self._door_check)
                acao = "verificando_wifi"
            self._save()
            return self.status(acao=acao)

    def _force(self, estado: str, motivo: str) -> None:
        self._event("manual")
        self.d.update(wifi_lost_at=None, door_at=None)
        self._cancel("absence"); self._cancel("door")
        self._set(estado, motivo)

    def mark_home(self) -> None:
        with self._lock:
            self._force(EM_CASA, "rotina manual")

    def reset(self) -> dict:
        with self._lock:
            self.d.update(wifi=None, chegada=None, seen_at=None)
            self._force(EM_CASA, "reset")
            return self.status(acao="reset")

    def away(self) -> dict:
        with self._lock:
            self.d["wifi"] = "disconnected"
            self._force(AUSENTE, "botão Saí")
            return self.status(acao="ausente")

    def test_arrival(self) -> dict:
        with self._lock:
            self._event("manual")
            self._arrive("teste de chegada")
            return self.status(acao="chegada_disparada")

    def status(self, **extra) -> dict:
        with self._lock:
            d, c = self.d, self.cfg
            lost = d["wifi_lost_at"]
            return {"ok": True, "estado": d["estado"], "desde": d["desde"], "gatilho": d["trigger"], "ultimo_evento": d["last_event"],
                    "wifi": d["wifi"], "use_door_sensor": c.use_door_sensor, "alexa_configurada": bool(c.vm_token and c.vm_device),
                    "ping_configurado": bool(c.phone_local_ip), "visto_em": d["seen_at"], "chegada": d["chegada"],
                    "ausente_em": lost + c.absence_timeout_s if lost else None, "janela_ate": d["window_until"], "porta_ultimo_pulso": d.get("door_last"),
                    "tempos": {"ausencia_min": c.absence_timeout_s // 60, "sem_ping_min": c.stale_timeout_s // 60,
                               "janela_porta_min": c.door_window_s // 60, "buffer_porta_s": c.door_buffer_s}, **extra}
