"""Dropzone: arquivos na rede local + prancheta de texto/links. IDs gerados pelo servidor (hex) => sem path traversal."""
from __future__ import annotations

import os
import re
import time
import uuid
from pathlib import Path

ID_RE = re.compile(r"^[0-9a-f]{32}$")
MAX_BOARD, MAX_TEXT = 30, 4000


def clean_name(raw: str) -> str:
    name = os.path.basename((raw or "").replace("\\", "/"))
    name = re.sub(r"[\x00-\x1f\x7f<>:\"|?*]", "", name).strip(" .")
    return (name or "arquivo")[:120]


class Drop:
    def __init__(self, cfg, db):
        self.cfg, self.db = cfg, db
        self.dir = Path(cfg.data_dir) / "dropzone"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.max_bytes = cfg.drop_max_mb * 1024 * 1024
        self.quota = cfg.drop_quota_mb * 1024 * 1024

    def usage(self) -> int:
        return self.db.one("SELECT IFNULL(SUM(size),0) s FROM files")["s"]

    def list(self) -> dict:
        return {"arquivos": self.db.all("SELECT id,name,size,ts FROM files ORDER BY ts DESC"), "usado": self.usage(),
                "cota": self.quota, "max_arquivo": self.max_bytes}

    def save(self, storage) -> dict:
        name = clean_name(storage.filename)
        if self.usage() >= self.quota:
            return {"ok": False, "status": 507, "detalhe": "cota da Dropzone cheia: limpe arquivos"}
        fid = uuid.uuid4().hex
        path = self.dir / fid
        storage.save(path)
        size = path.stat().st_size
        if size > self.max_bytes or self.usage() + size > self.quota:
            path.unlink(missing_ok=True)
            return {"ok": False, "status": 413, "detalhe": "arquivo excede o limite/cota"}
        self.db.run("INSERT INTO files(id,name,size,ts) VALUES(?,?,?,?)", (fid, name, size, time.time()))
        return {"ok": True, "id": fid, "name": name, "size": size}

    def path_of(self, fid: str):
        if not ID_RE.match(fid or ""):
            return None
        row = self.db.one("SELECT name FROM files WHERE id=?", (fid,))
        p = self.dir / fid
        return (p, row["name"]) if row and p.is_file() else None

    def clear(self, board: bool = False) -> dict:
        n = 0
        for f in self.dir.iterdir():                              # inclui órfãos de uploads interrompidos
            if f.is_file():
                f.unlink(missing_ok=True)
                n += 1
        self.db.run("DELETE FROM files")
        if board:
            self.db.run("DELETE FROM board")
        return {"ok": True, "removidos": n}

    # ---- prancheta
    def board(self) -> list:
        return self.db.all("SELECT id,text,ts FROM board ORDER BY id DESC")

    def board_add(self, text: str) -> dict:
        text = (text or "").strip()
        if not text:
            return {"ok": False, "detalhe": "texto vazio"}
        if len(text) > MAX_TEXT:
            return {"ok": False, "detalhe": f"máximo de {MAX_TEXT} caracteres"}
        bid = self.db.run("INSERT INTO board(text,ts) VALUES(?,?)", (text, time.time()))
        self.db.run("DELETE FROM board WHERE id NOT IN (SELECT id FROM board ORDER BY id DESC LIMIT ?)", (MAX_BOARD,))
        return {"ok": True, "id": bid}

    def board_delete(self, bid: int) -> bool:
        return self.db.run("DELETE FROM board WHERE id=?", (bid,)) > 0
