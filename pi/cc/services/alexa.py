"""Voz SOMENTE pela Alexa (Echo) via Voice Monkey. O tablet nunca fala. Sem token: registra em log (fallback)."""
from __future__ import annotations

import logging

import requests

log = logging.getLogger("cc.alexa")


class Alexa:
    def __init__(self, cfg):
        self.cfg = cfg

    def say(self, text: str) -> dict:
        c = self.cfg
        if not (c.vm_token and c.vm_device):
            log.warning("[ALEXA-FALLBACK] Voice Monkey não configurado. Frase: %s", text)
            return {"enviado": False, "motivo": "AGUARDANDO CONFIGURAÇÃO (CC_VOICEMONKEY_TOKEN / CC_VOICEMONKEY_DEVICE)", "texto": text}
        try:
            r = requests.post(c.vm_url, json={"token": c.vm_token, "device": c.vm_device, "speech": text, "language": c.vm_lang}, timeout=8)
        except requests.RequestException as e:
            log.warning("[ALEXA-FALLBACK] falha de rede (%s). Frase: %s", type(e).__name__, text)
            return {"enviado": False, "motivo": f"falha de rede: {type(e).__name__}", "texto": text}
        if r.ok:
            return {"enviado": True, "texto": text}
        log.warning("[ALEXA-FALLBACK] Voice Monkey HTTP %s. Frase: %s", r.status_code, text)
        return {"enviado": False, "motivo": f"Voice Monkey respondeu HTTP {r.status_code}", "texto": text}
