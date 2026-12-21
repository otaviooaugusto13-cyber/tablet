"""SQLite enxuto (WAL, synchronous=NORMAL para poupar o microSD). Uma conexão curta por operação."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, last_ts REAL NOT NULL, kind TEXT NOT NULL,
  src_ip TEXT NOT NULL, port INTEGER, detail TEXT, count INTEGER NOT NULL DEFAULT 1, acked INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS alerts_acked ON alerts(acked, last_ts);
CREATE TABLE IF NOT EXISTS vip(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS pending(vip_id INTEGER PRIMARY KEY, sender TEXT NOT NULL, count INTEGER NOT NULL, first_ts REAL NOT NULL, last_ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY, name TEXT NOT NULL, size INTEGER NOT NULL, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS board(id INTEGER PRIMARY KEY, text TEXT NOT NULL, ts REAL NOT NULL);
"""


class DB:
    def __init__(self, path: Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.tx() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)

    @contextmanager
    def tx(self):
        c = sqlite3.connect(self.path, timeout=5)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA synchronous=NORMAL")
        try:
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def all(self, sql: str, args=()) -> list:
        with self.tx() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    def one(self, sql: str, args=()):
        rows = self.all(sql, args)
        return rows[0] if rows else None

    def run(self, sql: str, args=()) -> int:
        with self.tx() as c:
            cur = c.execute(sql, args)
            return cur.lastrowid if cur.lastrowid else cur.rowcount
