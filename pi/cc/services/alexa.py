"""Voz SOMENTE pela Alexa (Echo) via Voice Monkey. O tablet nunca fala. Sem token: NÃO finge — devolve enviado=false e o motivo."""
from __future__ import annotations

import logging
import time
from urllib.parse import urlsplit

import requests

log = logging.getLogger("cc.alexa")
CFG_WAIT = "AGUARDANDO CONFIGURAÇÃO"


class Alexa:
    def __init__(self, cfg):
        self.cfg = cfg

    @property
    def configured(self) -> bool:
        return bool(self.cfg.vm_token and self.cfg.vm_device)

    def say(self, text: str) -> dict:
        c = self.cfg
        if not self.configured:
            log.warning("Voice Monkey não configurado: frase NÃO falada (%s)", text[:80])
            return {"enviado": False, "motivo": f"{CFG_WAIT} (CC_VOICEMONKEY_TOKEN / CC_VOICEMONKEY_DEVICE)", "texto": text}
        try:
            r = requests.post(c.vm_url, json={"token": c.vm_token, "device": c.vm_device, "speech": text, "language": c.vm_lang}, timeout=8)
        except requests.Timeout:
            log.warning("Voice Monkey: tempo esgotado")
            return {"enviado": False, "motivo": "Voice Monkey não respondeu em 8 s", "texto": text}
        except requests.RequestException as e:
            log.warning("Voice Monkey: falha de rede (%s)", type(e).__name__)
            return {"enviado": False, "motivo": f"falha de rede: {type(e).__name__}", "texto": text}
        if r.ok:
            log.info("Voice Monkey aceitou a frase")
            return {"enviado": True, "texto": text}
        motivo = "token recusado (HTTP %s)" % r.status_code if r.status_code in (401, 403) else f"Voice Monkey respondeu HTTP {r.status_code}"
        log.warning("Voice Monkey: %s", motivo)
        return {"enviado": False, "motivo": motivo, "texto": text}

    def test(self, speak: bool = False) -> dict:
        """Sem `speak`: só prova que o serviço é alcançável (NÃO valida token). Com `speak`: manda uma frase de teste de verdade."""
        c = self.cfg
        if not self.configured:
            return {"status": "unconfigured", "erro": "defina CC_VOICEMONKEY_TOKEN e CC_VOICEMONKEY_DEVICE"}
        t0 = time.perf_counter()
        if speak:
            r = self.say("Teste do Command Center.")
            ms = round((time.perf_counter() - t0) * 1000)
            return {"status": "ok" if r["enviado"] else "error", "latencia_ms": ms, "erro": None if r["enviado"] else r["motivo"], "validou_credenciais": True}
        host = urlsplit(c.vm_url)
        try:
            requests.head(f"{host.scheme}://{host.netloc}", timeout=5, allow_redirects=False)
        except requests.Timeout:
            return {"status": "error", "erro": f"{host.netloc} não respondeu em 5 s"}
        except requests.RequestException as e:
            return {"status": "error", "erro": f"{host.netloc} inalcançável ({type(e).__name__})"}
        return {"status": "ok", "latencia_ms": round((time.perf_counter() - t0) * 1000), "validou_credenciais": False,
                "detalhe": "serviço alcançável; as credenciais só são validadas ao falar (use 'Testar com voz')"}
