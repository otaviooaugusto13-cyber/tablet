"""Console de comando rápido: executor restrito por ALLOWLIST. Nada daqui chega a um shell; cada comando mapeia
para uma função Python ou para ferramentas já validadas em nettools."""
from __future__ import annotations

import shlex
import time

from . import nettools, sysinfo

HELP = """comandos disponíveis:
  status pi | status pc | status ps5 | status impressora | status pihole
  wake pc | shutdown pc confirmar | wake ps5
  ping <host> | traceroute <host> | nslookup <host> | whois <host> | portas <host> [22,80,443]
  scan rede
  alertas | ack alertas
  pihole pausar | pihole retomar
  limpar dropzone
  help"""


def _fmt_pi() -> str:
    s = sysinfo.status()
    ram = s["ram"] or {}
    pw = s["energia"]
    energia = ("indisponível" if not pw.get("disponivel") else
               ("OK" if not pw["agora"] else " / ".join(pw["agora"])) + (f" (desde o boot: {', '.join(pw['desde_boot'])})" if pw["desde_boot"] else ""))
    up = s["uptime_s"] or 0
    return (f"CPU {s['cpu_percent']}%  ·  RAM {ram.get('usada_mb')}/{ram.get('total_mb')} MB ({ram.get('percent')}%)\n"
            f"microSD {s['disco']['usado_gb']}/{s['disco']['total_gb']} GB ({s['disco']['percent']}%)\n"
            f"Temp {('%.1f °C' % s['temp_c']) if s['temp_c'] is not None else 'indisponível'}  ·  uptime {up // 86400}d {up % 86400 // 3600}h {up % 3600 // 60}min\n"
            f"Energia: {energia}")


def execute(ctx, line: str) -> dict:
    t0 = time.time()
    try:
        parts = shlex.split((line or "")[:200])
    except ValueError:
        return {"ok": False, "saida": "aspas não fechadas"}
    if not parts:
        return {"ok": False, "saida": HELP}
    cmd = [p.lower() for p in parts[:2]]
    arg = parts[1:] if parts[0].lower() in ("ping", "traceroute", "nslookup", "whois", "portas") else parts[2:]

    def done(ok: bool, out: str) -> dict:
        return {"ok": ok, "comando": " ".join(parts)[:200], "saida": out, "segundos": round(time.time() - t0, 1)}

    def tool(name: str) -> dict:
        if not arg:
            return done(False, f"uso: {name} <host>" + (" [portas]" if name == "portas" else ""))
        r = nettools.run_tool(name, arg[0], arg[1] if len(arg) > 1 else None)
        return done(r["ok"], r.get("saida") or r.get("erro", ""))

    def act(r: dict) -> dict:
        return done(bool(r.get("ok")), r.get("detalhe") or r.get("estado", ""))

    head = parts[0].lower()
    if head in ("help", "ajuda", "?"):
        return done(True, HELP)
    if head in nettools.TOOLS:
        return tool(head)
    if cmd == ["status", "pi"]:
        return done(True, _fmt_pi())
    if cmd == ["status", "pc"]:
        s = ctx.pc.status()
        return done(True, f"PC: {s['estado']}" + (f" (via {s['metodo']})" if s.get("metodo") else "") + (f" — {s['motivo']}" if s.get("motivo") else ""))
    if cmd == ["status", "ps5"]:
        s = ctx.devices.status()["ps5"]
        return done(True, f"PS5: {s['estado']}" + (f" — {s['motivo']}" if s.get("motivo") else ""))
    if cmd in (["status", "impressora"], ["status", "octoprint"]):
        s = ctx.printer.status()
        if s["estado"] != "ONLINE":
            return done(True, f"Impressora: {s['estado']} — {s.get('motivo', '')}")
        pr = f", {s['progresso']}%" if s.get("progresso") is not None else ""
        return done(True, f"Impressora: {s['octoprint_estado']}{pr}")
    if cmd == ["status", "pihole"]:
        s = ctx.pihole.status()
        if s["estado"] != "ONLINE":
            return done(True, f"Pi-hole: {s['estado']} — {s.get('motivo', '')}")
        return done(True, f"Pi-hole: bloqueio {s['bloqueio']}, {s['bloqueadas']} bloqueadas de {s['consultas']} ({s['percent_bloqueado']}%)")
    if cmd == ["wake", "pc"]:
        return act(ctx.pc.wake())
    if cmd == ["wake", "ps5"]:
        return act(ctx.devices.ps5_wake())
    if cmd == ["shutdown", "pc"]:
        if len(parts) >= 3 and parts[2].lower() in ("confirmar", "confirm", "sim"):
            return act(ctx.pc.shutdown())
        return done(False, "confirmação necessária. Digite:  shutdown pc confirmar")
    if cmd == ["scan", "rede"]:
        r = ctx.scan_lan()
        if not r.get("ok"):
            return done(False, r.get("erro", "falha"))
        rows = "\n".join(f"{h['ip']:<16} {h['mac'] or '—'}" for h in r["hosts"])
        return done(True, f"{r['rede']}: {len(r['hosts'])} dispositivos ativos ({r['segundos']} s)\n{rows}")
    if cmd == ["limpar", "dropzone"]:
        r = ctx.drop.clear()
        return done(True, f"{r['removidos']} arquivo(s) removido(s)")
    if cmd == ["alertas"]:
        a = ctx.security.list(10)
        if not a["alertas"]:
            return done(True, "nenhum alerta de segurança")
        lines = [f"{'●' if not x['acked'] else '○'} {time.strftime('%d/%m %H:%M:%S', time.localtime(x['last_ts']))}  {x['kind']:<9} {x['src_ip']}"
                 + (f":{x['port']}" if x["port"] else "") + (f"  x{x['count']}" if x["count"] > 1 else "") for x in a["alertas"]]
        return done(True, f"{a['nao_reconhecidos']} não reconhecido(s)\n" + "\n".join(lines))
    if cmd == ["ack", "alertas"]:
        return done(True, f"{ctx.security.ack('all')} alerta(s) reconhecido(s)")
    if cmd == ["pihole", "pausar"]:
        return act(ctx.pihole.pause())
    if cmd == ["pihole", "retomar"]:
        return act(ctx.pihole.resume())
    return done(False, f"comando não permitido: '{parts[0]}'. Digite help.")
