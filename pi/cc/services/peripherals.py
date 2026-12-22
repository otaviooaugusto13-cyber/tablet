"""Periféricos (mouse, teclado, fone, relógio, celular…): SÓ existem se uma fonte real estiver enviando.

Fontes aceitas (todas reais):
  • POST /api/peripherals/report  — qualquer coletor seu (script Bluetooth/ADB/KDE Connect/Tasker/MacroDroid)
  • agent.py (GET /api/peripherals) do PC/notebook, se CC_*_AGENT_URL estiver definido
  • Home Assistant (CC_HA_URL + CC_HA_TOKEN + CC_HA_ENTITIES), lendo sensores de bateria de verdade

Cada item tem `fonte` e `idade_s`. Passou de CC_PERIPH_TTL_S sem atualização = deixa de aparecer no HUD (fica só no Admin,
como "sem sinal"). Sem fonte = lista vazia: nenhum card, nenhum 0%, nenhum valor sorteado.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from typing import Optional

import requests

log = logging.getLogger("cc.services.periph")
TIPOS = ("mouse", "teclado", "fone", "relogio", "celular", "tablet", "outro")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,47}$")
MAX_ITEMS = 32


class PeriphError(ValueError):
    pass


def _clean_item(raw, fonte: str, now: float) -> dict:
    if not isinstance(raw, dict):
        raise PeriphError("cada dispositivo deve ser um objeto")
    nome = str(raw.get("nome") or "").strip()[:40]
    tipo = raw.get("tipo", "outro")
    pid = str(raw.get("id") or re.sub(r"[^a-z0-9]+", "-", nome.lower()).strip("-"))[:48]
    if not nome or not ID_RE.match(pid):
        raise PeriphError("dispositivo precisa de 'nome' (e 'id' simples, se informado)")
    if tipo not in TIPOS:
        raise PeriphError(f"tipo '{tipo}' inválido (use {', '.join(TIPOS)})")
    bat = raw.get("bateria")
    if bat is not None and (isinstance(bat, bool) or not isinstance(bat, (int, float)) or not 0 <= bat <= 100):
        raise PeriphError("bateria deve ser 0..100 (ou omitida se o aparelho não informa)")
    carregando = raw.get("carregando")
    if carregando is not None and not isinstance(carregando, bool):
        raise PeriphError("carregando deve ser true/false")
    return {"id": pid, "nome": nome, "tipo": tipo, "bateria": None if bat is None else round(float(bat)), "carregando": carregando,
            "conexao": (str(raw.get("conexao"))[:30] or None) if raw.get("conexao") else None, "fonte": fonte[:30], "ts": now}


class Peripherals:
    def __init__(self, cfg):
        self.cfg = cfg
        self._lock = threading.Lock()
        self._items: dict = {}                         # (fonte, id) -> item
        self._pull_at = 0.0
        self._pull_errors: dict = {}

    # ------------------------------------------------------------ entrada
    def report(self, payload) -> int:
        """Valida TUDO antes de guardar qualquer coisa. Devolve quantos itens foram aceitos."""
        if not isinstance(payload, dict):
            raise PeriphError("JSON deve ser um objeto")
        fonte = str(payload.get("fonte") or "").strip()
        if not re.fullmatch(r"[\w .:-]{1,30}", fonte):
            raise PeriphError("informe 'fonte' (nome do coletor, ex.: kdeconnect-s24)")
        devs = payload.get("dispositivos")
        if not isinstance(devs, list) or not 1 <= len(devs) <= MAX_ITEMS:
            raise PeriphError(f"'dispositivos' deve ser uma lista de 1..{MAX_ITEMS} itens")
        now = time.time()
        clean = [_clean_item(d, fonte, now) for d in devs]
        with self._lock:
            for it in clean:
                self._items[(fonte, it["id"])] = it
            if len(self._items) > 128:                                       # limite duro: descarta os mais velhos
                for k in sorted(self._items, key=lambda k: self._items[k]["ts"])[:len(self._items) - 128]:
                    del self._items[k]
        log.info("periféricos: %d item(ns) recebidos de '%s'", len(clean), fonte)
        return len(clean)

    # ------------------------------------------------------------ fontes puxadas
    def _pull_agent(self, label: str, url: str, token: str, now: float) -> None:
        r = requests.get(url + "/api/peripherals", headers={"X-CC-Token": token} if token else {}, timeout=2.5)
        if r.status_code == 404:
            raise LookupError("agent.py sem peripherals.json (sem fonte de periféricos nesse agente)")
        r.raise_for_status()
        j = r.json()
        items = j.get("dispositivos") if isinstance(j, dict) else None
        if not isinstance(items, list):
            raise ValueError("formato inesperado em /api/peripherals")
        ts = j.get("atualizado_em") if isinstance(j.get("atualizado_em"), (int, float)) else None
        if ts is None or now - ts > self.cfg.periph_ttl_s:
            raise LookupError("peripherals.json desatualizado (ninguém está atualizando o arquivo)")
        for raw in items:
            it = _clean_item(raw, label, ts)
            self._items[(label, it["id"])] = it

    def _pull_ha(self, now: float) -> None:
        c = self.cfg
        for ent in c.ha_entities:
            r = requests.get(f"{c.ha_url}/api/states/{ent['entity']}", headers={"Authorization": f"Bearer {c.ha_token}"}, timeout=3)
            if r.status_code in (401, 403):
                raise PermissionError("Home Assistant recusou o token")
            if r.status_code == 404:
                self._pull_errors[f"ha:{ent['entity']}"] = "entidade não existe no Home Assistant"
                continue
            r.raise_for_status()
            st = r.json().get("state")
            try:
                val = float(st)
            except (TypeError, ValueError):
                self._pull_errors[f"ha:{ent['entity']}"] = f"estado '{st}' (aparelho sem sinal)"
                self._items.pop(("homeassistant", ent["entity"].replace(".", "_")), None)
                continue
            if not 0 <= val <= 100:
                self._pull_errors[f"ha:{ent['entity']}"] = f"valor {val} fora de 0..100"
                continue
            self._pull_errors.pop(f"ha:{ent['entity']}", None)
            tipo = ent["tipo"] if ent["tipo"] in TIPOS else "outro"
            self._items[("homeassistant", ent["entity"].replace(".", "_"))] = {
                "id": ent["entity"].replace(".", "_"), "nome": ent["nome"], "tipo": tipo, "bateria": round(val), "carregando": None,
                "conexao": None, "fonte": "homeassistant", "ts": now}

    def refresh(self, force: bool = False) -> None:
        """Consulta as fontes puxadas (no máx. a cada 20 s, para vários tablets não multiplicarem requisições)."""
        c = self.cfg
        now = time.time()
        with self._lock:
            if not force and now - self._pull_at < 20:
                return
            self._pull_at = now
        jobs = []
        if c.pc_agent_url:
            jobs.append(("agent:pc", lambda: self._pull_agent("agent:pc", c.pc_agent_url, c.pc_agent_token, now)))
        if c.notebook_agent_url:
            jobs.append(("agent:notebook", lambda: self._pull_agent("agent:notebook", c.notebook_agent_url, c.notebook_agent_token, now)))
        if c.ha_url and c.ha_token and c.ha_entities:
            jobs.append(("homeassistant", lambda: self._pull_ha(now)))
        for name, fn in jobs:
            try:
                with self._lock:
                    fn()
                self._pull_errors.pop(name, None)
            except (requests.RequestException, PermissionError, LookupError, ValueError) as e:
                self._pull_errors[name] = str(e) if isinstance(e, (PermissionError, LookupError, PeriphError)) else f"{type(e).__name__}"

    # ------------------------------------------------------------ saída
    @property
    def has_sources(self) -> bool:
        c = self.cfg
        return bool(c.pc_agent_url or c.notebook_agent_url or (c.ha_url and c.ha_token and c.ha_entities)) or bool(self._items)

    def snapshot(self) -> dict:
        self.refresh()
        now, ttl = time.time(), self.cfg.periph_ttl_s
        with self._lock:
            items = [{**it, "idade_s": round(now - it["ts"]), "ativo": now - it["ts"] <= ttl} for it in self._items.values()]
            errs = dict(self._pull_errors)
        items.sort(key=lambda x: (x["tipo"], x["nome"]))
        return {"itens": [i for i in items if i["ativo"]], "sem_sinal": [i for i in items if not i["ativo"]], "erros": errs,
                "fontes_configuradas": self.has_sources, "ttl_s": ttl}

    def test(self) -> dict:
        self.refresh(force=True)
        snap = self.snapshot()
        if not snap["fontes_configuradas"]:
            return {"status": "unconfigured", "erro": "nenhuma fonte: configure CC_HA_*, CC_*_AGENT_URL ou envie POST /api/peripherals/report"}
        if snap["erros"] and not snap["itens"]:
            return {"status": "error", "erro": "; ".join(f"{k}: {v}" for k, v in snap["erros"].items())}
        return {"status": "ok", "detalhe": f"{len(snap['itens'])} periférico(s) com sinal",
                **({"erro": "; ".join(f"{k}: {v}" for k, v in snap["erros"].items())} if snap["erros"] else {})}
