"""Cliente de la cola compartida (Apps Script en producción, simulador local en pruebas)."""
from __future__ import annotations

import time

import requests


class ErrorCola(Exception):
    def __init__(self, code: str, msg: str):
        super().__init__(f"{code}: {msg}")
        self.code = code


class Cola:
    def __init__(self, url: str, token: str, timeout: int = 60):
        if not url:
            raise ErrorCola("CONFIG", "Falta cola.url (URL de la aplicación web de Apps Script)")
        self.url, self.token, self.timeout = url, token, timeout
        self.s = requests.Session()

    def llamar(self, accion: str, reintentos: int = 4, **datos) -> dict:
        espera = 2.0
        for i in range(reintentos + 1):
            try:
                r = self.s.post(self.url, json={"token": self.token, "accion": accion, "datos": datos},
                                timeout=self.timeout, allow_redirects=True)
                if r.status_code >= 500 or r.status_code == 429:
                    raise requests.HTTPError(f"HTTP {r.status_code}")
                try:
                    res = r.json()
                except ValueError:
                    raise ErrorCola("RESPUESTA", f"La cola no devolvió JSON (HTTP {r.status_code}). ¿URL de la app web correcta?")
                if res.get("code") == "OCUPADO" and i < reintentos:
                    time.sleep(espera)
                    espera *= 2
                    continue
                return res
            except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as e:
                if i == reintentos:
                    raise ErrorCola("RED", f"No se pudo contactar la cola: {type(e).__name__} {e}") from None
                time.sleep(espera)
                espera *= 2
        raise ErrorCola("RED", "Sin respuesta")

    def exigir(self, accion: str, **datos) -> dict:
        r = self.llamar(accion, **datos)
        if not r.get("ok"):
            raise ErrorCola(r.get("code", "ERROR"), r.get("error", ""))
        return r
