#!/usr/bin/env python3
"""Command Center · telemetria REAL do Desktop Windows -> Raspberry Pi.

Envia a cada 3 s (POST /api/pc/telemetry): CPU, RAM, GPU NVIDIA (nvidia-smi), temperaturas e tráfego de rede.
Nada é inventado: sensor que não existe vai como null e o painel mostra "—".

Uso (PowerShell):
    pip install -r requirements.txt
    $env:CC_PI_URL="http://192.168.0.20:5055"; $env:CC_PC_TOKEN="<mesmo CC_PC_TOKEN do .env da Pi>"
    python windows_agent.py
Opcional: copie .env.example para .env (mesma pasta) em vez de usar variáveis.

Temperatura da CPU no Windows: o psutil não lê. Abra o LibreHardwareMonitor > Options > Remote Web Server > Run (porta 8085)
e defina CC_LHM_URL=http://127.0.0.1:8085/data.json. Sem isso, cpu.temp_c vai null (o painel mostra "—").
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

try:
    import psutil
except ImportError:
    sys.exit("Instale as dependências:  pip install -r requirements.txt")


def load_env(path: str) -> None:
    try:
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("\"'"))
    except OSError:
        pass


load_env(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
PI_URL = os.environ.get("CC_PI_URL", "").rstrip("/")
TOKEN = os.environ.get("CC_PC_TOKEN", "")
INTERVAL = max(1.0, float(os.environ.get("CC_INTERVAL", "3")))
LHM_URL = os.environ.get("CC_LHM_URL", "")
NVSMI = shutil.which("nvidia-smi") or next(
    (p for p in (r"C:\Windows\System32\nvidia-smi.exe", r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe") if os.path.isfile(p)), None)
GB = 1024 ** 3


def _f(x):
    try:
        v = float(str(x).strip().split()[0])
        return v if v == v else None
    except (ValueError, IndexError):
        return None


def gpu_info():
    if not NVSMI:
        return None
    try:
        out = subprocess.run([NVSMI, "--query-gpu=name,utilization.gpu,temperature.gpu,memory.used,memory.total,power.draw",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip().splitlines()[0]
        n, util, temp, mu, mt, pw = [p.strip() for p in out.split(",")]
        return {"nome": n, "percent": _f(util), "temp_c": _f(temp), "vram_usada_mb": _f(mu), "vram_total_mb": _f(mt), "potencia_w": _f(pw)}
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        return None


def cpu_temp_lhm():
    """Procura no JSON do LibreHardwareMonitor o sensor de temperatura do pacote/Tctl/Tdie da CPU."""
    if not LHM_URL:
        return None
    try:
        with urllib.request.urlopen(LHM_URL, timeout=2) as r:
            tree = json.load(r)
    except (OSError, ValueError):
        return None
    best = []

    def walk(node, in_cpu):
        txt = str(node.get("Text", ""))
        in_cpu = in_cpu or any(k in txt for k in ("Ryzen", "Intel", "Core i", "AMD"))
        val = str(node.get("Value", ""))
        if in_cpu and val.endswith("°C") and any(k in txt for k in ("Package", "Tctl", "Tdie", "CPU")):
            v = _f(val.replace(",", "."))
            if v is not None:
                best.append(v)
        for ch in node.get("Children", []) or []:
            walk(ch, in_cpu)
    walk(tree, False)
    return round(max(best), 1) if best else None


_last = {"t": time.time(), "rx": 0, "tx": 0}
c0 = psutil.net_io_counters()
_last.update(rx=c0.bytes_recv, tx=c0.bytes_sent)


def net_rates():
    now, c = time.time(), psutil.net_io_counters()
    dt = max(now - _last["t"], 0.001)
    rx, tx = (c.bytes_recv - _last["rx"]) / dt, (c.bytes_sent - _last["tx"]) / dt
    _last.update(t=now, rx=c.bytes_recv, tx=c.bytes_sent)
    return {"rx_bps": round(max(rx, 0)), "tx_bps": round(max(tx, 0))}


def collect() -> dict:
    vm, freq = psutil.virtual_memory(), psutil.cpu_freq()
    return {"host": socket.gethostname(), "uptime_s": int(time.time() - psutil.boot_time()),
            "cpu": {"percent": psutil.cpu_percent(interval=None), "temp_c": cpu_temp_lhm(), "freq_mhz": round(freq.current) if freq else None},
            "ram": {"percent": vm.percent, "usada_gb": round((vm.total - vm.available) / GB, 1), "total_gb": round(vm.total / GB, 1)},
            "gpu": gpu_info(), "rede": net_rates()}


def send(payload: dict) -> str:
    req = urllib.request.Request(PI_URL + "/api/pc/telemetry", data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}"})
    try:
        with urllib.request.urlopen(req, timeout=4) as r:
            return "ok" if r.status == 200 else f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code} (token errado?)" if e.code in (401, 403) else f"HTTP {e.code}"
    except OSError as e:
        return f"Pi inacessível ({type(e).__name__})"


def main() -> int:
    if not PI_URL or not TOKEN:
        print("Defina CC_PI_URL e CC_PC_TOKEN (variáveis de ambiente ou arquivo .env ao lado do script).")
        return 2
    print(f"Telemetria -> {PI_URL} a cada {INTERVAL:.0f}s · GPU: {'nvidia-smi' if NVSMI else 'não detectada'} · temp CPU: {'LibreHardwareMonitor' if LHM_URL else 'desligada'}")
    psutil.cpu_percent(interval=None)                  # primeira leitura é descartada pelo psutil
    time.sleep(1)
    last_msg = ""
    while True:
        t0 = time.time()
        msg = send(collect())
        if msg != last_msg:                             # só imprime mudanças de estado
            print(time.strftime("%H:%M:%S"), msg)
            last_msg = msg
        time.sleep(max(0.2, INTERVAL - (time.time() - t0)))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
