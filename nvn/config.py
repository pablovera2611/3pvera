"""Carga de configuración por equipo.

Orden (lo posterior pisa lo anterior):
  1. valores por defecto de este archivo
  2. config/ejemplo.toml NO se lee: es solo una plantilla
  3. archivo de configuración del equipo   (--config, $NVN_CONFIG o ~/.nvn/config.toml)
  4. archivo de secretos                   (secretos = "..." en la config, o ~/.nvn/secretos.toml)
  5. variables de entorno NVN_* para secretos

Las credenciales viven fuera del repositorio (carpeta ~/.nvn por defecto).
"""
from __future__ import annotations

import copy
import os
import tomllib
from pathlib import Path
from typing import Any

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
DIR_USUARIO = Path(os.environ.get("NVN_HOME", Path.home() / ".nvn"))

DEFECTO: dict[str, Any] = {
    "equipo": {"nombre": "", "datos_dir": str(DIR_USUARIO / "datos")},
    "cola": {"url": "", "token": "", "reserva_seg": 900, "renovar_seg": 60, "espera_seg": 60},
    "drive": {
        "modo": "api",  # api | local (local = pruebas sin cuenta)
        "carpeta_raiz": "NVN Producción",
        "carpeta_raiz_id": "",
        "local_dir": "",
        "cliente_oauth": str(DIR_USUARIO / "cliente_oauth.json"),
        "token": str(DIR_USUARIO / "token_drive.json"),
    },
    "aviso": {
        "canal": "telegram",  # telegram | email | archivo
        "telegram_token": "",
        "telegram_chat_id": "",
        "email_smtp": "smtp.gmail.com",
        "email_puerto": 465,
        "email_usuario": "",
        "email_clave": "",
        "email_para": "",
        "archivo": "",
    },
    "elevenlabs": {
        "api_key": "",
        "voice_id": "",
        "model_id": "eleven_multilingual_v2",
        "formato": "mp3_44100_128",
        "estabilidad": 0.55,
        "similitud": 0.8,
        "estilo": 0.15,
        "velocidad": 0.92,
    },
    "editorial": {"comando": "", "timeout_seg": 900},
    "render": {
        "motor": "interno",  # interno | reel (tu kit REEL)
        "reel_dir": "",      # carpeta REEL (con reel.py y nvn-kit/) cuando motor = "reel"
        "python": "",        # Python que ejecuta reel.py / construir.py (vacío = el de nvn)
        "comando": "",  # comando propio (tiene prioridad sobre motor)
        "directorio": "",
        "timeout_seg": 3600,
        "ancho": 1080,
        "alto": 1920,
        "fps": 30,
    },
    "video": {
        "max_bytes": 100_000_000,
        "objetivo_bytes": 95_000_000,
        "audio_kbps": 128,
        "min_kbps_1080": 1500,
        "preset": "medium",
        "hilos": 0,
        "validar_decodificacion": True,
    },
    "portada": {"fuente": "", "segundo": None},
}

SECRETOS_ENV = {
    "NVN_COLA_TOKEN": ("cola", "token"),
    "NVN_TELEGRAM_TOKEN": ("aviso", "telegram_token"),
    "NVN_TELEGRAM_CHAT_ID": ("aviso", "telegram_chat_id"),
    "NVN_EMAIL_CLAVE": ("aviso", "email_clave"),
    "ELEVENLABS_API_KEY": ("elevenlabs", "api_key"),
    "NVN_ELEVENLABS_API_KEY": ("elevenlabs", "api_key"),
}


def _fusionar(base: dict, extra: dict) -> dict:
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _fusionar(base[k], v)
        else:
            base[k] = v
    return base


def _expandir(p: str, base: Path) -> Path:
    q = Path(os.path.expandvars(os.path.expanduser(p)))
    return q if q.is_absolute() else (base / q)


class ErrorConfig(Exception):
    pass


def _leer_toml(p: Path) -> dict:
    """Lee TOML tolerando BOM (Windows PowerShell/Bloc de notas lo agregan a veces)."""
    try:
        return tomllib.loads(p.read_text(encoding="utf-8-sig"))
    except tomllib.TOMLDecodeError as e:
        raise ErrorConfig(f"El archivo {p} tiene un error de formato: {e}. "
                          "Revisa que los valores estén entre comillas y use / en las rutas.") from None


class Config(dict):
    """Diccionario con accesos de conveniencia."""

    ruta: Path | None = None

    def sec(self, nombre: str) -> dict:
        return self[nombre]

    @property
    def equipo(self) -> str:
        return self["equipo"]["nombre"]

    @property
    def datos_dir(self) -> Path:
        base = self.ruta.parent if self.ruta else Path.cwd()
        return _expandir(self["equipo"]["datos_dir"], base)

    def ruta_relativa(self, valor: str) -> Path:
        base = self.ruta.parent if self.ruta else Path.cwd()
        return _expandir(valor, base)


def cargar(ruta: str | os.PathLike | None = None, extra: dict | None = None) -> Config:
    cfg = Config(copy.deepcopy(DEFECTO))
    archivo = Path(ruta or os.environ.get("NVN_CONFIG") or DIR_USUARIO / "config.toml")
    if archivo.exists():
        datos = _leer_toml(archivo)
        secretos = datos.pop("secretos", None)
        _fusionar(cfg, datos)
        cfg.ruta = archivo.resolve()
        sec_path = _expandir(secretos, archivo.parent) if secretos else DIR_USUARIO / "secretos.toml"
    else:
        sec_path = DIR_USUARIO / "secretos.toml"
    if sec_path.exists():
        _fusionar(cfg, _leer_toml(sec_path))
    for env, (sec, clave) in SECRETOS_ENV.items():
        if os.environ.get(env):
            cfg[sec][clave] = os.environ[env]
    if extra:
        _fusionar(cfg, extra)
    if not cfg["equipo"]["nombre"]:
        import socket

        cfg["equipo"]["nombre"] = socket.gethostname().lower()
    return cfg
