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


# ------------------------------------------------------------------ rota padrão / interfaces (NADA é fixo no código)
TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
_VIRTUAL_PREFIX = ("lo", "docker", "br-", "veth", "virbr", "tailscale", "ts", "tun", "tap", "wg", "zt")


def parse_proc_route(text: str) -> Optional[dict]:
    """/proc/net/route: destino 00000000 + flag GATEWAY(2) + UP(1); vence a menor métrica."""
    best = None
    for line in (text or "").splitlines()[1:]:
        f = line.split()
        if len(f) < 8 or f[1] != "00000000":
            continue
        try:
            flags, metric = int(f[3], 16), int(f[6])
            gw = socket.inet_ntoa(bytes.fromhex(f[2])[::-1])
        except (ValueError, OSError):
            continue
        if flags & 3 == 3 and gw != "0.0.0.0" and (best is None or metric < best[0]):
            best = (metric, gw, f[0])
    return {"gateway": best[1], "iface": best[2]} if best else None


def parse_ip_route(out: str) -> Optional[dict]:
    """`ip -4 route show default` → 'default via 192.168.3.1 dev wlan0 ... metric 600'."""
    best = None
    for line in (out or "").splitlines():
        m = re.match(r"default\s+via\s+(\d+\.\d+\.\d+\.\d+)\s+dev\s+(\S+)(?:.*?metric\s+(\d+))?", line.strip())
        if m:
            metric = int(m.group(3) or 0)
            if best is None or metric < best[0]:
                best = (metric, m.group(1), m.group(2))
    return {"gateway": best[1], "iface": best[2]} if best else None


def default_route() -> Optional[dict]:
    try:
        with open("/proc/net/route", encoding="utf-8") as f:
            r = parse_proc_route(f.read())
        if r:
            return r
    except OSError:
        pass
    code, out = run(["ip", "-4", "route", "show", "default"], timeout=3)
    return parse_ip_route(out) if code == 0 else None


def _mac_of(iface: str) -> Optional[str]:
    try:
        with open(f"/sys/class/net/{iface}/address", encoding="utf-8") as f:
            mac = f.read().strip().upper()
        return mac if re.fullmatch(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", mac) else None
    except OSError:
        return None


def is_tailscale(iface: str, ip: str) -> bool:
    try:
        return iface.startswith("tailscale") or ipaddress.ip_address(ip) in TAILSCALE_NET
    except ValueError:
        return False


def net_info(gateway_override: str = "", iface_override: str = "", ips: Optional[list] = None, route: Optional[dict] = None) -> dict:
    """IP LAN real (interface da rota padrão), IP Tailscale, interface e gateway. Parâmetros `ips`/`route` só para testes."""
    ips = local_ips() if ips is None else ips
    route = (default_route() if route is None else route) or {}
    ts = next((x for x in ips if is_tailscale(x["iface"], x["ip"])), None)
    candidates = [x for x in ips if not is_tailscale(x["iface"], x["ip"]) and not x["iface"].startswith(_VIRTUAL_PREFIX)]
    lan = None
    for want in (iface_override, route.get("iface")):            # 1) override do .env  2) interface da rota padrão
        if want:
            lan = next((x for x in candidates if x["iface"] == want), None)
            if lan:
                break
    if lan is None:
        lan = next((x for x in candidates if x["iface"].startswith(("eth", "en", "wlan", "wl"))), candidates[0] if candidates else None)
    gw = gateway_override or route.get("gateway")
    out = {"lan": None, "tailscale": None, "gateway": {"ip": gw, "origem": "CC_GATEWAY" if gateway_override else ("rota padrão" if gw else None)} if gw else None,
           "interfaces": [{"iface": x["iface"], "ip": x["ip"], "prefix": x["prefix"], "tailscale": is_tailscale(x["iface"], x["ip"])} for x in ips]}
    if lan:
        net = ipaddress.ip_network(f"{lan['ip']}/{lan['prefix']}", strict=False)
        out["lan"] = {"ip": lan["ip"], "iface": lan["iface"], "prefix": lan["prefix"], "cidr": str(net), "mac": _mac_of(lan["iface"])}
    if ts:
        out["tailscale"] = {"ip": ts["ip"], "iface": ts["iface"]}
    out["hostname"] = socket.gethostname()
    return out


def lan_ip(prefer_prefix: str = "") -> Optional[str]:
    info = net_info()
    return info["lan"]["ip"] if info["lan"] else None


def ip_in_lan(ip: str, info: dict) -> Optional[bool]:
    """True/False se o IP pertence à sub-rede LAN (ou ao Tailscale); None se não dá para saber."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if addr in TAILSCALE_NET:
        return True
    if not info.get("lan"):
        return None
    return addr in ipaddress.ip_network(info["lan"]["cidr"])


def suggest_ip(ip: str, info: dict) -> Optional[str]:
    """Erro de digitação comum: '192.68.x.y' em vez de '192.168.x.y'. Só sugere se a correção cair NA sub-rede real."""
    for bad, good in (("192.68.", "192.168."), ("192.186.", "192.168."), ("192.169.", "192.168.")):
        if ip.startswith(bad):
            fixed = good + ip[len(bad):]
            if ip_in_lan(fixed, info):
                return fixed
    return None


_scan_lock = threading.Lock()
_scan_cache: dict = {"ts": 0, "data": None}
_names: dict = {}                                          # ip -> (ts, hostname|None): DNS reverso lento nunca trava a varredura


def _reverse_names(ips: list, budget_s: float = 2.5) -> dict:
    """Hostname por DNS reverso, em paralelo e com orçamento de tempo. O que não responder fica sem nome (None)."""
    from concurrent.futures import wait
    now = time.time()
    todo = [ip for ip in ips if ip not in _names or now - _names[ip][0] > 600]
    if todo:
        ex = ThreadPoolExecutor(max_workers=16)
        def one(ip):
            try:
                return socket.gethostbyaddr(ip)[0].split(".")[0]
            except OSError:
                return None
        futs = {ex.submit(one, ip): ip for ip in todo}
        done, _pending = wait(futs, timeout=budget_s)
        for f in done:
            _names[futs[f]] = (now, f.result())
        ex.shutdown(wait=False)                              # threads pendentes terminam sozinhas; não seguramos a resposta
    return {ip: _names.get(ip, (0, None))[1] for ip in ips}


def lan_scan(cidr: str = "", cache_s: int = 30, iface: str = "", ping_fn=None) -> dict:
    """Varredura de sub-rede (até /22): ping paralelo + tabela de vizinhos (MAC) + DNS reverso. Saída 100% real:
    cada linha tem IP, MAC, hostname e tempo de resposta (ms) — None quando o host só respondeu por ARP."""
    ping_fn = ping_fn or ping
    if not _scan_lock.acquire(blocking=False):
        return {"ok": False, "erro": "já existe uma varredura em andamento"}
    try:
        cached = _scan_cache["data"]
        if cached and time.time() - _scan_cache["ts"] < cache_s and cached.get("cidr") == (cidr or None):
            return cached
        net = None
        info = net_info(iface_override=iface)
        if cidr:
            try:
                net = ipaddress.ip_network(cidr, strict=False)
            except ValueError:
                return {"ok": False, "erro": "CC_LAN_CIDR inválido"}
        elif info["lan"]:
            net = ipaddress.ip_network(info["lan"]["cidr"], strict=False)
        if net is None:
            return {"ok": False, "erro": "não foi possível descobrir a sub-rede (defina CC_LAN_CIDR)"}
        if net.num_addresses > 1024:
            net = ipaddress.ip_network(f"{net.network_address}/22", strict=False)
        hosts = [str(h) for h in net.hosts()]
        t0 = time.time()
        with ThreadPoolExecutor(max_workers=24) as ex:
            pings = dict(zip(hosts, ex.map(ping_fn, hosts)))
        alive = [h for h, r in pings.items() if r["ok"]]
        macs = {}
        code, out = run(["ip", "neigh", "show"], timeout=3)
        for line in out.splitlines() if code == 0 else []:
            m = re.match(r"(\d+\.\d+\.\d+\.\d+)\s.*lladdr\s+([0-9a-fA-F:]{17})", line)
            if m:
                macs[m.group(1)] = m.group(2).upper()
        for ip in macs:                                  # ping pode ser bloqueado, mas o ARP respondeu
            if ip in pings and ip not in alive and ipaddress.ip_address(ip) in net:
                alive.append(ip)
        order = sorted(set(alive), key=lambda x: tuple(int(p) for p in x.split(".")))
        names = _reverse_names(order)
        me, gw = (info["lan"] or {}).get("ip"), (info["gateway"] or {}).get("ip")
        rows = [{"ip": h, "mac": macs.get(h) or (info["lan"] or {}).get("mac") if h == me else macs.get(h), "hostname": names.get(h),
                 "ms": pings[h]["ms"] if pings[h]["ok"] else None, "papel": "Esta Pi" if h == me else ("Gateway" if h == gw else None)}
                for h in order]
        data = {"ok": True, "rede": str(net), "analisados": len(hosts), "segundos": round(time.time() - t0, 1), "hosts": rows, "cidr": cidr or None}
        _scan_cache.update(ts=time.time(), data=data)
        return data
    finally:
        _scan_lock.release()
