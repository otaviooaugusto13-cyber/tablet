"""Configurações seguras editáveis pelo painel Admin (sem mexer em tokens/segredos).

Valores do .env são o PADRÃO; o que o Admin salvar vai para data/settings.json e passa a valer na hora (sem reiniciar),
sobrescrevendo os atributos correspondentes do Config. Segredos (tokens, senhas, local_keys) NUNCA passam por aqui.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

log = logging.getLogger("cc.services.settings")

MODULES = ("pc", "notebook", "presenca", "luzes", "rede", "impressora", "pihole", "perifericos", "pi", "clima")
THEMES = ("dark", "light")

# chave -> (tipo, mín, máx, atributo no Config, fator). "s" = texto; "i" = inteiro; fator converte minutos -> segundos.
SCHEMA = {
    "pc_name": ("s", 1, 40, "pc_name", 1),
    "notebook_name": ("s", 1, 40, "notebook_name", 1),
    "printer_name": ("s", 1, 40, "printer_name", 1),
    "pc_stale_s": ("i", 5, 300, "pc_stale_s", 1),
    "absence_timeout_min": ("i", 1, 1440, "absence_timeout_s", 60),
    "stale_timeout_min": ("i", 0, 1440, "stale_timeout_s", 60),
    "door_window_min": ("i", 1, 60, "door_window_s", 60),
    "door_buffer_s": ("i", 0, 300, "door_buffer_s", 1),
    "alert_cpu_temp": ("i", 40, 120, "alert_cpu_temp", 1),
    "alert_gpu_temp": ("i", 40, 120, "alert_gpu_temp", 1),
    "alert_ram": ("i", 50, 100, "alert_ram", 1),
    "alert_disk": ("i", 50, 100, "alert_disk", 1),
    "alert_pi_temp": ("i", 40, 100, "alert_pi_temp", 1),
    "pi_url": ("s", 0, 200, "public_url", 1),
}


class SettingsError(ValueError):
    pass


class Settings:
    def __init__(self, cfg, on_change=None):
        self.cfg = cfg
        self.path = Path(cfg.data_dir) / "settings.json"
        self.on_change = on_change
        self._lock = threading.Lock()
        self.saved: dict = {}
        self.defaults = {k: self._current(k) for k in SCHEMA}
        self.defaults["theme_default"] = cfg.theme_default
        self.defaults["modules"] = {m: m not in cfg.modules_off for m in MODULES}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self.apply(raw, persist=False, strict=False)
        except (OSError, ValueError):
            pass

    def _current(self, key: str):
        _t, _lo, _hi, attr, fac = SCHEMA[key]
        v = getattr(self.cfg, attr)
        return v // fac if isinstance(v, int) and fac > 1 else v

    # ------------------------------------------------------------ leitura
    def get(self) -> dict:
        out = {k: self._current(k) for k in SCHEMA}
        out["theme_default"] = self.cfg.theme_default
        out["modules"] = {m: m not in self.cfg.modules_off for m in MODULES}
        return out

    def meta(self) -> dict:
        return {k: {"tipo": "texto" if t == "s" else "inteiro", "min": lo, "max": hi, "padrao": self.defaults[k]}
                for k, (t, lo, hi, _a, _f) in SCHEMA.items()}

    # ------------------------------------------------------------ escrita
    def apply(self, data: dict, persist: bool = True, strict: bool = True) -> dict:
        """Valida TUDO antes de aplicar qualquer coisa. Com strict=False (leitura do disco), chaves ruins são ignoradas."""
        if not isinstance(data, dict):
            raise SettingsError("corpo deve ser um objeto JSON")
        clean: dict = {}
        for k, v in data.items():
            try:
                clean[k] = self._validate(k, v)
            except SettingsError:
                if strict:
                    raise
                log.warning("configuração salva ignorada: %s", k)
        with self._lock:
            if "modules" in clean:                                   # atualização parcial: mantém os demais como estão
                clean["modules"] = {**{m: m not in self.cfg.modules_off for m in MODULES}, **clean["modules"]}
            for k, v in clean.items():
                if k == "theme_default":
                    self.cfg.theme_default = v
                elif k == "modules":
                    self.cfg.modules_off = {m for m, on in v.items() if not on}
                else:
                    attr, fac = SCHEMA[k][3], SCHEMA[k][4]
                    setattr(self.cfg, attr, v * fac if isinstance(v, int) else v)
            if persist and clean:
                self.saved = {**self._load_disk(), **clean}
                self._save()
            else:
                self.saved.update(clean)
        if clean:
            log.info("configurações alteradas: %s", ", ".join(sorted(clean)))
            if self.on_change:
                try:
                    self.on_change(set(clean))
                except Exception:                                    # noqa: BLE001
                    log.exception("falha ao aplicar configurações em tempo real")
        return self.get()

    def _validate(self, k: str, v):
        if k == "theme_default":
            if v not in THEMES:
                raise SettingsError("theme_default deve ser dark ou light")
            return v
        if k == "modules":
            if not isinstance(v, dict) or any(m not in MODULES or not isinstance(on, bool) for m, on in v.items()):
                raise SettingsError(f"modules: use {{módulo: true|false}} com módulos em {', '.join(MODULES)}")
            return v
        if k not in SCHEMA:
            raise SettingsError(f"configuração desconhecida: {k}")
        t, lo, hi, _a, _f = SCHEMA[k]
        if t == "s":
            if not isinstance(v, str):
                raise SettingsError(f"{k}: precisa ser texto")
            v = "".join(ch for ch in v if ch.isprintable()).strip()
            if not lo <= len(v) <= hi:
                raise SettingsError(f"{k}: tamanho {lo}..{hi}")
            if k == "pi_url" and v and not v.startswith(("http://", "https://")):
                raise SettingsError("pi_url deve começar com http:// ou https://")
            return v.rstrip("/") if k == "pi_url" else v
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise SettingsError(f"{k}: inteiro entre {lo} e {hi}")
        return v

    def reset(self) -> dict:
        with self._lock:
            self.saved = {}
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass
        out = self.apply(self.defaults, persist=False)
        self.saved = {}
        return out

    def _load_disk(self) -> dict:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.saved, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as e:
            log.warning("não consegui gravar settings.json: %s", e)
