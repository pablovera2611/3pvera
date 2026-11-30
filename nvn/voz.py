"""Narración con ElevenLabs (opcional). Si ya hay audio en el caso, no se vuelve a generar."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import requests

API = "https://api.elevenlabs.io/v1/text-to-speech/{voice}"


class ErrorVoz(Exception):
    pass


def disponible(cfg: dict) -> bool:
    return bool(cfg.get("api_key") and cfg.get("voice_id"))


def generar(cfg: dict, texto: str, salida: Path) -> Path:
    """Genera audio/narracion.mp3. Guarda .meta.json con la huella del guion usado."""
    if not disponible(cfg):
        raise ErrorVoz("ElevenLabs no configurado (api_key / voice_id)")
    texto = texto.strip()
    if not texto:
        raise ErrorVoz("Guion vacío")
    salida = Path(salida)
    meta = salida.with_suffix(".meta.json")
    huella = hashlib.sha256(texto.encode()).hexdigest()[:16]
    if salida.exists() and salida.stat().st_size > 0:
        return salida  # nunca pagar dos veces
    body = {
        "text": texto,
        "model_id": cfg.get("model_id", "eleven_multilingual_v2"),
        "language_code": "es",
        "voice_settings": {
            "stability": cfg.get("estabilidad", 0.55),
            "similarity_boost": cfg.get("similitud", 0.8),
            "style": cfg.get("estilo", 0.15),
            "speed": cfg.get("velocidad", 0.92),
            "use_speaker_boost": True,
        },
    }
    try:
        r = requests.post(API.format(voice=cfg["voice_id"]), params={"output_format": cfg.get("formato", "mp3_44100_128")},
                          headers={"xi-api-key": cfg["api_key"], "accept": "audio/mpeg"}, json=body, timeout=300)
    except requests.RequestException as e:
        raise ErrorVoz(f"ElevenLabs no respondió: {type(e).__name__}") from None
    if r.status_code == 400 and "language_code" in r.text:
        body.pop("language_code")
        r = requests.post(API.format(voice=cfg["voice_id"]), params={"output_format": cfg.get("formato", "mp3_44100_128")},
                          headers={"xi-api-key": cfg["api_key"], "accept": "audio/mpeg"}, json=body, timeout=300)
    if r.status_code != 200 or not r.content:
        raise ErrorVoz(f"ElevenLabs respondió {r.status_code}: {r.text[:300]}")
    salida.parent.mkdir(parents=True, exist_ok=True)
    tmp = salida.with_suffix(".parcial")
    tmp.write_bytes(r.content)
    tmp.replace(salida)
    meta.write_text(json.dumps({"fuente": "elevenlabs", "voice_id": cfg["voice_id"], "model_id": body["model_id"],
                                "guion_sha": huella}, indent=2), encoding="utf-8")
    return salida


def guion_cambio(audio: Path, texto: str) -> bool:
    meta = Path(audio).with_suffix(".meta.json")
    if not meta.exists():
        return False
    try:
        m = json.loads(meta.read_text(encoding="utf-8"))
    except Exception:
        return False
    return m.get("guion_sha") != hashlib.sha256(texto.strip().encode()).hexdigest()[:16]
