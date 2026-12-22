"""Telemetria real da Raspberry Pi lida direto de /proc, /sys e vcgencmd (sem psutil, sem simulação)."""
from __future__ import annotations

import os
import shutil
import socket
import threading
import time
from typing import Optional

from . import netutil

_lock = threading.Lock()
_prev: Optional[tuple] = None          # (ts, total, idle)

# bits de `vcgencmd get_throttled`
BITS_NOW = {0: ("Subtensão (fonte fraca)", "crit"), 1: ("Frequência limitada", "warn"),
            2: ("Throttling ativo", "crit"), 3: ("Limite de temperatura atingido", "warn")}
BITS_PAST = {16: "subtensão", 17: "frequência limitada", 18: "throttling", 19: "limite de temperatura"}


def _read(path: str) -> Optional[str]:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def _cpu_times() -> Optional[tuple]:
    raw = _read("/proc/stat")
    if not raw:
        return None
    vals = [int(x) for x in raw.splitlines()[0].split()[1:9]]
    return sum(vals), vals[3] + vals[4]               # total, idle+iowait


def cpu_percent() -> Optional[float]:
    global _prev
    with _lock:
        cur = _cpu_times()
        if cur is None:
            return None
        now = time.time()
        if _prev is None or now - _prev[0] < 0.4:
            time.sleep(0.25)
            first, cur = cur, _cpu_times()
            base = (now, first[0], first[1]) if _prev is None else _prev
        else:
            base = _prev
        d_total, d_idle = cur[0] - base[1], cur[1] - base[2]
        _prev = (time.time(), cur[0], cur[1])
        return round(100.0 * (1 - d_idle / d_total), 1) if d_total > 0 else 0.0


def memory() -> Optional[dict]:
    raw = _read("/proc/meminfo")
    if not raw:
        return None
    m = {l.split(":")[0]: int(l.split()[1]) for l in raw.splitlines() if ":" in l and len(l.split()) >= 2}
    total, avail = m.get("MemTotal", 0), m.get("MemAvailable", 0)
    st, sf = m.get("SwapTotal", 0), m.get("SwapFree", 0)
    return {"total_mb": round(total / 1024), "usada_mb": round((total - avail) / 1024),
            "percent": round(100 * (total - avail) / total, 1) if total else None,
            "swap_total_mb": round(st / 1024), "swap_usada_mb": round((st - sf) / 1024)}


def temperature() -> Optional[float]:
    raw = _read("/sys/class/thermal/thermal_zone0/temp")
    if raw and raw.strip().lstrip("-").isdigit():
        return round(int(raw.strip()) / 1000, 1)
    code, out = netutil.run(["vcgencmd", "measure_temp"], timeout=3)
    if code == 0 and "=" in out:
        try:
            return float(out.split("=")[1].replace("'C", "").strip())
        except ValueError:
            return None
    return None


def throttled() -> dict:
    code, out = netutil.run(["vcgencmd", "get_throttled"], timeout=3)
    if code != 0 or "=" not in out:
        return {"disponivel": False, "motivo": out[:120] if out else "vcgencmd indisponível"}
    try:
        val = int(out.split("=")[1].strip(), 16)
    except ValueError:
        return {"disponivel": False, "motivo": "saída inesperada do vcgencmd"}
    return {"disponivel": True, "raw": f"0x{val:X}",
            "agora": [BITS_NOW[b][0] for b in BITS_NOW if val >> b & 1],
            "desde_boot": [BITS_PAST[b] for b in BITS_PAST if val >> b & 1],
            "subtensao_agora": bool(val & 1), "throttling_agora": bool(val >> 2 & 1)}


def status() -> dict:
    mem, disk = memory(), shutil.disk_usage("/")
    up = _read("/proc/uptime")
    rss = None
    st = _read("/proc/self/status") or ""
    for line in st.splitlines():
        if line.startswith("VmRSS:"):
            rss = round(int(line.split()[1]) / 1024, 1)
    model = (_read("/proc/device-tree/model") or "").strip("\x00\n ")
    th, temp = throttled(), temperature()
    try:
        load = [round(x, 2) for x in os.getloadavg()]
    except (OSError, AttributeError):
        load = None

    alertas = []
    if th.get("disponivel"):
        for b, (msg, lvl) in BITS_NOW.items():
            if int(th["raw"], 16) >> b & 1:
                alertas.append({"nivel": lvl, "msg": msg})
        if th["desde_boot"] and not th["agora"]:
            alertas.append({"nivel": "warn", "msg": "Desde o boot ocorreu: " + ", ".join(th["desde_boot"])})
    if temp is not None:
        if temp >= 80:
            alertas.append({"nivel": "crit", "msg": f"Superaquecimento: {temp:.1f} °C"})
        elif temp >= 70:
            alertas.append({"nivel": "warn", "msg": f"Temperatura alta: {temp:.1f} °C"})
    if mem and mem["percent"] and mem["percent"] >= 90:
        alertas.append({"nivel": "warn", "msg": f"RAM em {mem['percent']}%"})
    disk_pct = round(100 * disk.used / disk.total, 1)
    if disk_pct >= 90:
        alertas.append({"nivel": "warn", "msg": f"microSD em {disk_pct}%"})

    return {
        "ts": time.time(), "host": socket.gethostname(), "modelo": model or None,
        "cpu_percent": cpu_percent(), "load": load, "ram": mem,
        "disco": {"total_gb": round(disk.total / 1e9, 1), "usado_gb": round(disk.used / 1e9, 1), "percent": disk_pct},
        "temp_c": temp, "uptime_s": int(float(up.split()[0])) if up else None,
        "energia": th, "processo_rss_mb": rss, "ips": netutil.local_ips(), "alertas": alertas,
        "rede": netutil.net_info(),
    }
