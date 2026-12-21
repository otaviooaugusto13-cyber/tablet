"""Protocolos (1 clique) e rotinas (bom-dia / cheguei). Cada passo devolve o resultado REAL; nada é presumido.

Para mudar o que um protocolo faz, edite as funções `proto_*` abaixo (cada passo é uma linha)."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]
CFG_WAIT = "AGUARDANDO CONFIGURAÇÃO"

# Hook de agenda: acrescente funções  provider(ctx, now) -> [{"hora": "14:00", "titulo": "Reunião"}]
AGENDA_PROVIDERS: list = []


def agenda_hoje(ctx, now) -> list:
    out = []
    for p in AGENDA_PROVIDERS:
        try:
            out.extend(p(ctx, now) or [])
        except Exception:                                            # noqa: BLE001  provedor externo não derruba a rotina
            pass
    return sorted(out, key=lambda e: e.get("hora", ""))


def _now(cfg):
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(cfg.tz))
    except Exception:                                                # noqa: BLE001
        return datetime.now()


def _step(name: str, fn) -> dict:
    try:
        r = fn()
    except Exception as e:                                           # noqa: BLE001
        return {"passo": name, "ok": False, "detalhe": f"erro: {type(e).__name__}"}
    return {"passo": name, "ok": bool(r.get("ok")), "detalhe": r.get("detalhe") or r.get("estado") or "",
            "pulado": r.get("estado") == CFG_WAIT}


def _parallel(steps: list) -> list:
    with ThreadPoolExecutor(max_workers=4) as ex:
        return list(ex.map(lambda s: _step(*s), steps))


# ------------------------------------------------------------------ protocolos
def _pc_wake_if_needed(ctx) -> dict:
    if ctx.pc.status().get("estado") == "ONLINE":
        return {"ok": True, "detalhe": "PC já estava ligado"}
    return ctx.pc.wake()


def proto_trabalho(ctx) -> dict:
    steps = [("Ligar PC", lambda: _pc_wake_if_needed(ctx)),
             ("Acordar tela do tablet", lambda: ctx.tablet.screen("on")),
             ("Acender luzes", lambda: ctx.lights.toggle("all", True))]
    return {"protocolo": "trabalho", "passos": _parallel(steps)}


def proto_bancada(ctx) -> dict:
    st = ctx.printer.status()
    return {"protocolo": "bancada", "ui": "printer", "passos": [
        {"passo": "Impressora 3D", "ok": st.get("estado") == "ONLINE", "pulado": st.get("estado") == CFG_WAIT,
         "detalhe": st.get("motivo") or (f"{st['progresso']}% concluído" if st.get("imprimindo") and st.get("progresso") is not None else st.get("octoprint_estado", st.get("estado")))}]}


def _pc_off_if_needed(ctx) -> dict:
    if ctx.pc.status().get("estado") == "OFFLINE":
        return {"ok": True, "detalhe": "PC já estava desligado"}
    return ctx.pc.shutdown()


def proto_boa_noite(ctx) -> dict:
    steps = [("Desligar PC", lambda: _pc_off_if_needed(ctx)),
             ("Apagar luzes e LEDs", lambda: ctx.lights.toggle("all", False))]
    res = _parallel(steps)
    # a tela do tablet apaga 3 s depois, para a resposta chegar ao HUD antes
    threading.Timer(3.0, lambda: ctx.tablet.screen("off")).start()
    res.append({"passo": "Apagar tela do tablet", "ok": bool(ctx.cfg.adb_target), "pulado": not ctx.cfg.adb_target,
                "detalhe": "a tela apagará em 3 s" if ctx.cfg.adb_target else CFG_WAIT})
    return {"protocolo": "boa-noite", "passos": res}


PROTOCOLS = {"trabalho": proto_trabalho, "bancada": proto_bancada, "boa-noite": proto_boa_noite}
NEEDS_CONFIRM = {"boa-noite"}


# ------------------------------------------------------------------ frases para a Alexa
def _dur(sec) -> str:
    sec = int(sec or 0)
    h, m = divmod(sec // 60, 60)
    if h and m:
        return f"{h} hora{'s' if h > 1 else ''} e {m} minuto{'s' if m != 1 else ''}"
    if h:
        return f"{h} hora{'s' if h > 1 else ''}"
    return f"{m} minuto{'s' if m != 1 else ''}" if m else "menos de um minuto"


def frase_data(now) -> str:
    verbo = "Agora é" if now.hour == 1 else "Agora são"
    return f"{verbo} {now:%H:%M} de {DIAS[now.weekday()]}, {now.day} de {MESES[now.month - 1]}."


def frase_clima(w: dict, cidade: str) -> str:
    if not w.get("ok"):
        return "Não consegui consultar o clima agora."
    s = f"Em {cidade}, {w['temp_c']} graus e {w['condicao']} agora; máxima de {w['max_c']} e mínima de {w['min_c']}"
    p = w.get("chuva_pct")
    if p is not None:
        s += f", com {p}% de chance de chuva."
        if p >= 50:
            s += " Leve o guarda-chuva."
    else:
        s += "."
    return s


def frase_impressora(st: dict, nome: str, verbose: bool = False) -> str:
    if st.get("imprimindo") or st.get("pausada"):
        pct = st.get("progresso")
        s = f"A {nome} está {'pausada' if st.get('pausada') else 'imprimindo'}"
        s += f", {pct:.0f} por cento" if pct is not None else ""
        if st.get("restante_s"):
            s += f", faltam {_dur(st['restante_s'])}"
        return s + "."
    if verbose and st.get("estado") == "ONLINE" and st.get("conectada"):
        return f"A {nome} está livre."
    return ""


def frase_vips(pend: list) -> str:
    if not pend:
        return ""                                                    # sem VIP pendente: não fala nada sobre mensagens
    nomes = [p["nome"] for p in pend]
    lista = nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1]
    return f"Você tem {'mensagem' if len(nomes) == 1 else 'mensagens'} de {lista}."


def frase_agenda(evs: list) -> str:
    if not evs:
        return ""
    return "Na agenda de hoje: " + "; ".join(f"{e.get('hora', '')} {e.get('titulo', '')}".strip() for e in evs[:4]) + "."


def _briefing(ctx, abertura: str, verbose_printer: bool) -> tuple:
    now = _now(ctx.cfg)
    with ThreadPoolExecutor(max_workers=3) as ex:
        fw, fp = ex.submit(ctx.weather.get), ex.submit(ctx.printer.status)
        w, p = fw.result(), fp.result()
    partes = [abertura, frase_data(now), frase_clima(w, ctx.cfg.city),
              frase_impressora(p, ctx.cfg.printer_name, verbose_printer),
              frase_vips(ctx.vip.pending()), frase_agenda(agenda_hoje(ctx, now))]
    return " ".join(x for x in partes if x), {"clima": w, "impressora": p}


def rotina_bom_dia(ctx) -> dict:
    with ThreadPoolExecutor(max_workers=2) as ex:
        tablet = ex.submit(ctx.tablet.screen, "on")
        frase, dados = _briefing(ctx, "Bom dia.", False)
        alexa = ctx.alexa.say(frase)
        return {"ok": True, "frase": frase, "alexa": alexa, "tablet": tablet.result(), "dados": dados}


def rotina_cheguei(ctx) -> dict:
    with ThreadPoolExecutor(max_workers=2) as ex:
        proto = ex.submit(proto_trabalho, ctx)
        frase, dados = _briefing(ctx, "Bem-vindo de volta.", True)
        alexa = ctx.alexa.say(frase)
        return {"ok": True, "frase": frase, "alexa": alexa, "protocolo": proto.result(), "dados": dados}
