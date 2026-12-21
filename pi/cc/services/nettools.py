"""NetTools: diagnóstico real executado NA Raspberry Pi. Anti command-injection:
  1) alvo validado (IP ou hostname RFC-1123; sem espaço, ';', '|', '$', '`', '-' inicial)  2) subprocess com LISTA, shell=False
  3) ferramenta escolhida de uma lista fixa  4) no máximo 2 execuções simultâneas  5) saída truncada e com timeout."""
from __future__ import annotations

import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import netutil

TOOLS = ("ping", "traceroute", "whois", "nslookup", "portas")
_sem = threading.BoundedSemaphore(2)


def _resolve_fallback(host: str) -> tuple:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        return 1, f"{host}: não resolvido ({e.strerror})"
    return 0, "(nslookup não instalado; resolvido pelo sistema)\n" + "\n".join(sorted({i[4][0] for i in infos}))


def _ports(host: str, ports: list) -> tuple:
    with ThreadPoolExecutor(max_workers=min(10, len(ports))) as ex:
        res = list(ex.map(lambda p: (p, netutil.tcp_check(host, p, 1.5)), ports))
    lines = []
    for p, r in res:
        if r["ok"]:
            lines.append(f"{p}/tcp  ABERTA   ({r['ms']} ms)")
        elif r["refused"]:
            lines.append(f"{p}/tcp  fechada  (host respondeu: conexão recusada)")
        else:
            lines.append(f"{p}/tcp  sem resposta (filtrada ou host fora)")
    return 0, "\n".join(lines)


def run_tool(tool: str, target: str, ports=None) -> dict:
    if tool not in TOOLS:
        return {"ok": False, "erro": "ferramenta não permitida", "permitidas": list(TOOLS)}
    host = netutil.valid_host(target)
    if not host:
        return {"ok": False, "erro": "alvo inválido: informe um IP ou domínio (ex.: 8.8.8.8, steampowered.com)"}
    plist = None
    if tool == "portas":
        plist = netutil.parse_ports(ports or "22,80,443")
        if not plist:
            return {"ok": False, "erro": "portas inválidas: use até 10 números entre 1 e 65535 (ex.: 22,80,443)"}
    if not _sem.acquire(blocking=False):
        return {"ok": False, "erro": "Pi ocupada com outros diagnósticos; tente em alguns segundos"}
    t0 = time.time()
    try:
        if tool == "ping":
            code, out = netutil.run(["ping", "-c", "4", "-W", "2", host], timeout=15)
        elif tool == "traceroute":
            code, out = netutil.run(["traceroute", "-n", "-w", "2", "-q", "1", "-m", "20", host], timeout=40)
            if code == 127:
                code, out = netutil.run(["tracepath", "-n", "-m", "20", host], timeout=40)
        elif tool == "whois":
            code, out = netutil.run(["whois", host], timeout=20, max_out=8000)
        elif tool == "nslookup":
            code, out = netutil.run(["nslookup", host], timeout=10)
            if code == 127:
                code, out = _resolve_fallback(host)
        else:
            code, out = _ports(host, plist)
    finally:
        _sem.release()
    hint = ""
    if code == 127:
        hint = {"traceroute": "sudo apt install traceroute", "whois": "sudo apt install whois", "ping": "sudo apt install iputils-ping"}.get(tool, "")
    return {"ok": code == 0, "ferramenta": tool, "alvo": host, "codigo": code, "saida": out, "segundos": round(time.time() - t0, 1),
            **({"instalar": hint} if hint else {})}


def game_latency(targets: list) -> list:
    """Latência TCP (3 amostras) até o front-end de cada serviço. NÃO mede o servidor da partida (o painel avisa isso)."""
    def one(t):
        samples = [netutil.tcp_check(t["host"], t["port"], 2.0) for _ in range(3)]
        oks = [s["ms"] for s in samples if s["ok"]]
        return {"nome": t["name"], "host": t["host"], "disponivel": bool(oks), "ms": round(sum(oks) / len(oks), 1) if oks else None,
                "min_ms": min(oks) if oks else None, "perda": round(100 * (3 - len(oks)) / 3)}
    with ThreadPoolExecutor(max_workers=5) as ex:
        return list(ex.map(one, targets))
