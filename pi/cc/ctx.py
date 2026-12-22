"""Contêiner de serviços (um por processo). Os blueprints pegam tudo daqui via get_ctx()."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from flask import current_app


@dataclass
class Ctx:
    cfg: Any
    db: Any
    pc: Any = None
    devices: Any = None
    lights: Any = None
    printer: Any = None
    pihole: Any = None
    tablet: Any = None
    obs: Any = None
    alexa: Any = None
    weather: Any = None
    drop: Any = None
    vip: Any = None
    security: Any = None
    presence: Any = None
    honeypot: Any = None
    events: Any = None
    settings: Any = None
    machines: Any = None
    peripherals: Any = None
    hud: Any = None
    diag: Any = None
    extra: dict = field(default_factory=dict)

    def scan_lan(self) -> dict:
        from .services import netutil
        return netutil.lan_scan(self.cfg.lan_cidr, iface=self.cfg.lan_iface)


def get_ctx() -> Ctx:
    return current_app.extensions["cc"]
