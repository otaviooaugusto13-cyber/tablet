"""Utilitários de rede/processo. Regra de ouro: subprocess SEMPRE com lista de argumentos, nunca shell=True."""
from __future__ import annotations

import ipaddress
import re
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from ..config import HOST_RE

MAX_OUT = 20_000
_TIME_RE = re.compile(r"time[=<]\s*([\d.]+)\s*ms")


def run(args: list, timeout: float = 10.0, max_out: int = MAX_OUT) -> tuple:
    """Executa um comando (lista!) e devolve (código, saída). 127 = binário ausente, 124 = tempo esgotado."""
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, shell=False,
                           stdin=subprocess.DEVNULL, errors="replace")
        out = (p.stdout or "") + (("\n" + p.stderr) if p.stderr and p.returncode else "")
        return p.returncode, out.strip()[:max_out]
    except FileNotFoundError:
        return 127, f"ferramenta '{args[0]}' não está instalada nesta máquina"
    except subprocess.TimeoutExpired as e:
        partial = (e.stdout or b"")
        partial = partial.decode("utf-8", "replace") if isinstance(partial, bytes) else (partial or "")
        return 124, (partial.strip()[:max_out] + f"\n[tempo esgotado após {timeout:.0f}s]").strip()
    except OSError as e:
        return 126, f"falha ao executar: {e}"


def valid_host(s: str) -> Optional[str]:
    """Aceita só IPv4/IPv6 ou hostname RFC-1123. Rejeita espaços, ';', '|', '$', '-' inicial, URLs etc."""
    s = (s or "").strip()
    if not s or len(s) > 253 or s.startswith("-"):
        return None
    try:
        return str(ipaddress.ip_address(s))
    except ValueError:
        pass
    return s.lower() if HOST_RE.match(s) and not s.endswith("-") else None


def parse_ports(raw, limit: int = 10) -> Optional[list]:
    items = [p for p in re.split(r"[,\s]+", str(raw or "").strip()) if p]
    if not items or len(items) > limit or not all(p.isdigit() and 1 <= int(p) <= 65535 for p in items):
        return None
    return sorted({int(p) for p in items})


def ping(host: str, count: int = 1, timeout_s: int = 1) -> dict:
    """ICMP via binário ping do sistema. Devolve {ok, ms, disponivel}."""
    code, out = run(["ping", "-c", str(count), "-W", str(timeout_s), host], timeout=count * (timeout_s + 1) + 2)
    if code == 127:
        return {"ok": False, "ms": None, "disponivel": False}
    ms = [float(x) for x in _TIME_RE.findall(out)]
    return {"ok": bool(ms), "ms": round(sum(ms) / len(ms), 1) if ms else None, "disponivel": True}


def tcp_check(host: str, port: int, timeout: float = 1.0) -> dict:
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return {"ok": True, "ms": round((time.perf_counter() - t0) * 1000, 1), "refused": False}
    except ConnectionRefusedError:                       # recusou = host VIVO (porta fechada)
        return {"ok": False, "ms": round((time.perf_counter() - t0) * 1000, 1), "refused": True}
    except OSError:
        return {"ok": False, "ms": None, "refused": False}


def reachability(host: str, tcp_ports: tuple = ()) -> dict:
    """Alcançável? ping primeiro; se bloqueado (Windows/Switch), tenta TCP (aceitar OU recusar prova que o host vive)."""
    p = ping(host)
    if p["ok"]:
        return {"online": True, "metodo": "ping", "ms": p["ms"]}
    for port in tcp_ports:
        t = tcp_check(host, port, 1.0)
        if t["ok"] or t["refused"]:
            return {"online": True, "metodo": f"tcp:{port}", "ms": t["ms"]}
    return {"online": False, "metodo": None, "ms": None}


def wake_on_lan(mac: str, broadcast: str = "255.255.255.255") -> None:
    hexmac = re.sub(r"[^0-9A-Fa-f]", "", mac or "")
    if len(hexmac) != 12:
        raise ValueError("MAC inválido (use AA:BB:CC:DD:EE:FF)")
    packet = b"\xff" * 6 + bytes.fromhex(hexmac) * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for port in (9, 7):
            s.sendto(packet, (broadcast, port))


def local_ips() -> list:
    code, out = run(["ip", "-4", "-o", "addr", "show"], timeout=3)
    res = []
    if code == 0:
        for line in out.splitlines():
            m = re.search(r"^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)/(\d+)", line)
            if m and not m.group(2).startswith("127."):
                res.append({"iface": m.group(1), "ip": m.group(2), "prefix": int(m.group(3))})
    return res


def lan_ip(prefer_prefix: str = "") -> Optional[str]:
    ips = local_ips()
    for x in ips:                                        # prefere eth0/wlan0 a tailscale0/docker
        if x["iface"].startswith(("eth", "en", "wlan", "wl")):
            return x["ip"]
    return ips[0]["ip"] if ips else None


_scan_lock = threading.Lock()
_scan_cache: dict = {"ts": 0, "data": None}


def lan_scan(cidr: str = "", cache_s: int = 30) -> dict:
    """Varredura de sub-rede (até /22): ping paralelo + tabela de vizinhos (MAC). Saída 100% real."""
    if not _scan_lock.acquire(blocking=False):
        return {"ok": False, "erro": "já existe uma varredura em andamento"}
    try:
        cached = _scan_cache["data"]
        if cached and time.time() - _scan_cache["ts"] < cache_s and cached.get("cidr") == (cidr or None):
            return cached
        net = None
        if cidr:
            try:
                net = ipaddress.ip_network(cidr, strict=False)
            except ValueError:
                return {"ok": False, "erro": "CC_LAN_CIDR inválido"}
        else:
            for x in local_ips():
                if x["iface"].startswith(("eth", "en", "wlan", "wl")):
                    net = ipaddress.ip_network(f"{x['ip']}/{x['prefix']}", strict=False)
                    break
        if net is None:
            return {"ok": False, "erro": "não foi possível descobrir a sub-rede (defina CC_LAN_CIDR)"}
        if net.num_addresses > 1024:
            net = ipaddress.ip_network(f"{net.network_address}/22", strict=False)
        hosts = [str(h) for h in net.hosts()]
        t0 = time.time()
        with ThreadPoolExecutor(max_workers=24) as ex:
            alive = [h for h, r in zip(hosts, ex.map(lambda h: ping(h)["ok"], hosts)) if r]
        macs = {}
        code, out = run(["ip", "neigh", "show"], timeout=3)
        for line in out.splitlines() if code == 0 else []:
            m = re.match(r"(\d+\.\d+\.\d+\.\d+)\s.*lladdr\s+([0-9a-fA-F:]{17})", line)
            if m:
                macs[m.group(1)] = m.group(2).upper()
        for ip, mac in macs.items():                     # ping pode ser bloqueado, mas o ARP respondeu
            if ip in hosts and ip not in alive and ipaddress.ip_address(ip) in net:
                alive.append(ip)
        rows = [{"ip": h, "mac": macs.get(h)} for h in sorted(set(alive), key=lambda x: tuple(int(p) for p in x.split(".")))]
        data = {"ok": True, "rede": str(net), "analisados": len(hosts), "segundos": round(time.time() - t0, 1), "hosts": rows, "cidr": cidr or None}
        _scan_cache.update(ts=time.time(), data=data)
        return data
    finally:
        _scan_lock.release()
