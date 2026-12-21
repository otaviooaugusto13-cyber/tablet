"""Clima real via Open-Meteo (gratuito, sem chave). Cache de 10 min para não martelar a API."""
from __future__ import annotations

import threading
import time

import requests

WMO = {0: "céu limpo", 1: "predominantemente limpo", 2: "parcialmente nublado", 3: "nublado", 45: "neblina", 48: "neblina com geada",
       51: "garoa fraca", 53: "garoa", 55: "garoa forte", 56: "garoa congelante", 57: "garoa congelante forte",
       61: "chuva fraca", 63: "chuva", 65: "chuva forte", 66: "chuva congelante", 67: "chuva congelante forte",
       71: "neve fraca", 73: "neve", 75: "neve forte", 77: "grãos de neve", 80: "pancadas de chuva fracas",
       81: "pancadas de chuva", 82: "pancadas de chuva fortes", 85: "pancadas de neve", 86: "pancadas de neve fortes",
       95: "trovoada", 96: "trovoada com granizo", 99: "trovoada com granizo forte"}


class Weather:
    def __init__(self, cfg):
        self.cfg = cfg
        self._lock = threading.Lock()
        self._c = {"ts": 0.0, "v": None}

    def get(self) -> dict:
        with self._lock:
            if self._c["v"] and time.time() - self._c["ts"] < 600:
                return self._c["v"]
        c = self.cfg
        params = {"latitude": c.lat, "longitude": c.lon, "timezone": c.tz, "forecast_days": 1,
                  "current": "temperature_2m,weather_code,precipitation",
                  "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max"}
        try:
            r = requests.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=8)
            r.raise_for_status()
            j = r.json()
            cur, day = j["current"], j["daily"]
            v = {"ok": True, "cidade": c.city, "temp_c": round(cur["temperature_2m"]), "codigo": cur["weather_code"],
                 "condicao": WMO.get(cur["weather_code"], "condição desconhecida"),
                 "max_c": round(day["temperature_2m_max"][0]), "min_c": round(day["temperature_2m_min"][0]),
                 "chuva_pct": day["precipitation_probability_max"][0]}
        except (requests.RequestException, KeyError, IndexError, ValueError, TypeError) as e:
            with self._lock:
                if self._c["v"]:                                   # dado antigo é melhor que nada, mas marcado como tal
                    return {**self._c["v"], "defasado": True}
            return {"ok": False, "erro": f"Open-Meteo indisponível ({type(e).__name__})"}
        with self._lock:
            self._c.update(ts=time.time(), v=v)
        return v
