"""Radar de intrusão: armazenamento de alertas + Honeypot (portas-isca) + detecção básica de port scan.

Como funciona (honesto): o honeypot ABRE portas-isca na Pi. Nenhum serviço legítimo usa essas portas, então QUALQUER
conexão é suspeita. Quando a mesma origem toca em várias iscas dentro de uma janela curta, vira alerta 'portscan'.
Limite: scanners que só olham portas que você não deixou como isca (ex.: só 22/80/443) não são vistos.
Uma thread única com `selectors`; nada é respondido à conexão (ela é fechada na hora).
"""
from __future__ import annotations

import logging
import selectors
import socket
import threading
import time
from collections import defaultdict, deque

from . import netutil

log = logging.getLogger("cc.security")
KEEP_ROWS = 500
DEDUPE_S = 60
SCAN_COOLDOWN_S = 300


class Security:
    def __init__(self, db):
        self.db = db

    def record(self, kind: str, ip: str, port, detail: str = "") -> int:
        now = time.time()
        row = self.db.one("SELECT id FROM alerts WHERE acked=0 AND kind=? AND src_ip=? AND IFNULL(port,-1)=IFNULL(?,-1) AND last_ts>?",
                          (kind, ip, port, now - DEDUPE_S))
        if row:
            self.db.run("UPDATE alerts SET count=count+1, last_ts=? WHERE id=?", (now, row["id"]))
            return row["id"]
        rid = self.db.run("INSERT INTO alerts(ts,last_ts,kind,src_ip,port,detail) VALUES(?,?,?,?,?,?)", (now, now, kind, ip, port, detail[:200]))
        self.db.run("DELETE FROM alerts WHERE id NOT IN (SELECT id FROM alerts ORDER BY id DESC LIMIT ?)", (KEEP_ROWS,))
        return rid

    def list(self, limit: int = 60) -> dict:
        rows = self.db.all("SELECT id,ts,last_ts,kind,src_ip,port,detail,count,acked FROM alerts ORDER BY acked ASC, last_ts DESC LIMIT ?", (limit,))
        unacked = self.db.one("SELECT COUNT(*) n FROM alerts WHERE acked=0")["n"]
        return {"alertas": rows, "nao_reconhecidos": unacked}

    def ack(self, which) -> int:
        if which == "all":
            return self.db.run("UPDATE alerts SET acked=1 WHERE acked=0")
        return self.db.run("UPDATE alerts SET acked=1 WHERE id=? AND acked=0", (int(which),))


class Honeypot(threading.Thread):
    def __init__(self, cfg, security: Security):
        super().__init__(name="honeypot", daemon=True)
        self.cfg, self.sec = cfg, security
        self.bound: list = []
        self.failed: dict = {}
        self._stop_ev = threading.Event()
        self._hits = defaultdict(deque)
        self._last_scan: dict = {}
        self._own = {"ts": 0.0, "ips": set()}

    def info(self) -> dict:
        return {"ativo": self.is_alive() and bool(self.bound), "portas": self.bound, "falhas": self.failed}

    def stop(self) -> None:
        self._stop_ev.set()

    def _ignored(self, ip: str) -> bool:
        if ip.startswith("127.") or ip in self.cfg.honeypot_ignore:
            return True
        if time.time() - self._own["ts"] > 60:                   # IPs da própria Pi (não alertar contra si mesma)
            self._own.update(ts=time.time(), ips={x["ip"] for x in netutil.local_ips()})
        return ip in self._own["ips"]

    def _on_hit(self, ip: str, port: int) -> None:
        if self._ignored(ip):
            return
        now = time.time()
        dq = self._hits[ip]
        dq.append((now, port))
        while dq and now - dq[0][0] > self.cfg.scan_window_s:
            dq.popleft()
        self.sec.record("honeypot", ip, port, f"conexão à porta-isca {port}")
        ports = sorted({p for _, p in dq})
        if len(ports) >= self.cfg.scan_threshold and now - self._last_scan.get(ip, 0) > SCAN_COOLDOWN_S:
            self._last_scan[ip] = now
            self.sec.record("portscan", ip, None, "varredura de portas: " + ", ".join(map(str, ports)))
            log.warning("PORT SCAN de %s nas portas %s", ip, ports)
        if len(self._hits) > 1000:
            self._hits.pop(next(iter(self._hits)))

    def run(self) -> None:
        sel = selectors.DefaultSelector()
        for port in self.cfg.honeypot_ports:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("0.0.0.0", port))
                s.listen(16)
                s.setblocking(False)
                sel.register(s, selectors.EVENT_READ, port)
                self.bound.append(port)
            except OSError as e:
                self.failed[port] = f"{e.strerror or e}"
                log.warning("isca na porta %s indisponível: %s", port, e)
        if not self.bound:
            return
        log.info("honeypot ativo nas portas %s", self.bound)
        while not self._stop_ev.is_set():
            for key, _ in sel.select(timeout=1.0):
                try:
                    conn, addr = key.fileobj.accept()
                except OSError:
                    continue
                conn.close()                                       # nunca responde nada
                try:
                    self._on_hit(addr[0], key.data)
                except Exception:                                  # noqa: BLE001  o radar não pode morrer
                    log.exception("falha ao registrar alerta")
        for key in list(sel.get_map().values()):
            key.fileobj.close()
