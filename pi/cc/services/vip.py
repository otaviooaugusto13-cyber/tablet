"""Lista VIP + notificações pendentes. Privacidade: só o NOME do remetente é recebido; texto de mensagem nunca.
Remetentes que não são VIP são descartados (nem chegam a ser gravados)."""
from __future__ import annotations

import re
import time
import unicodedata

MAX_VIPS = 100
NAME_RE = re.compile(r"^[\w .'’-]{1,40}$", re.UNICODE)


def norm(s: str) -> list:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    return [t for t in re.split(r"[^a-z0-9]+", s) if t]


class VIP:
    def __init__(self, db, ttl_h: int = 48):
        self.db, self.ttl = db, ttl_h * 3600

    def list(self) -> list:
        return self.db.all("SELECT id,name,created FROM vip ORDER BY name COLLATE NOCASE")

    def add(self, name: str) -> dict:
        name = re.sub(r"\s+", " ", (name or "").strip())
        if not NAME_RE.match(name) or not norm(name):
            return {"ok": False, "detalhe": "nome inválido (1–40 caracteres: letras, números, espaço, ponto, hífen)"}
        if self.db.one("SELECT COUNT(*) n FROM vip")["n"] >= MAX_VIPS:
            return {"ok": False, "detalhe": f"limite de {MAX_VIPS} VIPs"}
        if self.db.one("SELECT id FROM vip WHERE name=?", (name,)):
            return {"ok": False, "detalhe": "esse VIP já existe"}
        vid = self.db.run("INSERT INTO vip(name,created) VALUES(?,?)", (name, time.time()))
        return {"ok": True, "id": vid, "name": name}

    def remove(self, vid: int) -> bool:
        self.db.run("DELETE FROM pending WHERE vip_id=?", (vid,))
        return self.db.run("DELETE FROM vip WHERE id=?", (vid,)) > 0

    def match(self, sender: str):
        """VIP cujo nome (todas as palavras) aparece no remetente. 'Lívia' casa com 'Lívia Souza'; o mais específico vence."""
        toks = set(norm(sender))
        best = None
        for v in self.list():
            vt = norm(v["name"])
            if vt and set(vt) <= toks and (best is None or len(vt) > len(norm(best["name"]))):
                best = v
        return best

    def notify(self, sender: str) -> dict:
        sender = re.sub(r"\s+", " ", (sender or "").strip())[:60]
        if not sender:
            return {"ok": False, "detalhe": "remetente vazio"}
        v = self.match(sender)
        if not v:
            return {"ok": True, "vip": False}
        now = time.time()
        if self.db.one("SELECT vip_id FROM pending WHERE vip_id=?", (v["id"],)):
            self.db.run("UPDATE pending SET count=count+1, last_ts=?, sender=? WHERE vip_id=?", (now, sender, v["id"]))
        else:
            self.db.run("INSERT INTO pending(vip_id,sender,count,first_ts,last_ts) VALUES(?,?,?,?,?)", (v["id"], sender, 1, now, now))
        return {"ok": True, "vip": True, "nome": v["name"]}

    def clear(self, sender: str = "") -> int:
        if sender:
            v = self.match(sender)
            return self.db.run("DELETE FROM pending WHERE vip_id=?", (v["id"],)) if v else 0
        return self.db.run("DELETE FROM pending")

    def pending(self) -> list:
        self.db.run("DELETE FROM pending WHERE last_ts<?", (time.time() - self.ttl,))
        return self.db.all("SELECT v.id vip_id, v.name nome, p.count, p.last_ts FROM pending p JOIN vip v ON v.id=p.vip_id ORDER BY p.last_ts DESC")
