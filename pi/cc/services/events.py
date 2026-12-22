"""Registro de eventos REAIS (presença, luzes, rede, serviços, erros) para o painel Admin.

Alimentado pelos próprios `logging` dos serviços (loggers `cc.*`): nada é escrito à mão aqui. Fica num anel em memória
(+ um .jsonl curto no disco para sobreviver a reinício, com rotação por tamanho para poupar o microSD).
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Optional

CANAIS = ("presenca", "luzes", "rede", "servicos", "sistema")
FILTROS = ("todos", "erro") + CANAIS
_CANAL_POR_LOGGER = {"presence": "presenca", "lights": "luzes", "net": "rede", "alexa": "servicos", "services": "servicos"}
_NIVEL = {logging.INFO: "info", logging.WARNING: "aviso", logging.ERROR: "erro", logging.CRITICAL: "erro"}
MAX_FILE = 512 * 1024


class EventLog:
    def __init__(self, path: Optional[Path], maxlen: int = 500):
        self.path = Path(path) if path else None
        self.maxlen = maxlen
        self._d: deque = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._seq = 0
        self._load()

    # ------------------------------------------------------------ disco
    def _load(self) -> None:
        if not self.path:
            return
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines()[-self.maxlen:]:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict) and "msg" in e and "ts" in e:
                    self._seq += 1
                    e["id"] = self._seq
                    self._d.append(e)
        except OSError:
            pass

    def _append(self, e: dict) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists() and self.path.stat().st_size > MAX_FILE:
                keep = list(self._d)[-self.maxlen // 2:]
                self.path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in keep), encoding="utf-8")
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({k: v for k, v in e.items() if k != "id"}, ensure_ascii=False) + "\n")
        except OSError:
            pass                                                     # log nunca derruba o serviço

    # ------------------------------------------------------------ API
    def add(self, canal: str, nivel: str, msg: str, ts: Optional[float] = None) -> dict:
        canal = canal if canal in CANAIS else "sistema"
        with self._lock:
            self._seq += 1
            e = {"id": self._seq, "ts": ts or time.time(), "canal": canal, "nivel": nivel, "msg": str(msg)[:400]}
            self._d.append(e)
            self._append(e)
        return e

    def list(self, filtro: str = "todos", limit: int = 50) -> list:
        limit = max(1, min(int(limit), self.maxlen))
        with self._lock:
            items = list(self._d)
        if filtro == "erro":
            items = [e for e in items if e["nivel"] in ("erro", "aviso")]
        elif filtro in CANAIS:
            items = [e for e in items if e["canal"] == filtro]
        return items[-limit:][::-1]                                  # mais recente primeiro

    def clear(self) -> int:
        with self._lock:
            n = len(self._d)
            self._d.clear()
            if self.path:
                try:
                    self.path.write_text("", encoding="utf-8")
                except OSError:
                    pass
        return n


class _Bridge(logging.Handler):
    def __init__(self, log: EventLog):
        super().__init__(level=logging.INFO)
        self.log = log

    def emit(self, record: logging.LogRecord) -> None:
        try:
            parts = record.name.split(".")
            canal = _CANAL_POR_LOGGER.get(parts[1], "sistema") if len(parts) > 1 else "sistema"
            nivel = _NIVEL.get(record.levelno, "info" if record.levelno < logging.WARNING else "erro")
            msg = record.getMessage()
            if record.exc_info and record.exc_info[0]:
                msg += f" [{record.exc_info[0].__name__}]"
            self.log.add(canal, nivel, msg, ts=record.created)
        except Exception:                                            # noqa: BLE001
            pass


def attach(log: EventLog) -> None:
    """Liga o registro aos loggers `cc.*` (remove ligação antiga: create_app pode rodar mais de uma vez)."""
    root = logging.getLogger("cc")
    for h in list(root.handlers):
        if isinstance(h, _Bridge):
            root.removeHandler(h)
    root.addHandler(_Bridge(log))
    if root.level == logging.NOTSET or root.level > logging.INFO:
        root.setLevel(logging.INFO)
