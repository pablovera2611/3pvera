"""Aviso al celular: Telegram (por defecto), correo (opcional) o archivo (pruebas)."""
from __future__ import annotations

import json
import smtplib
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

import requests


class ErrorAviso(Exception):
    pass


def componer(titulo: str, enlace: str, descripcion: str, extra: list[str] | None = None) -> str:
    partes = [f"🎬 NVN listo para publicar: {titulo}", "", f"Drive: {enlace}"]
    for e in extra or []:
        partes.append(f"⚠️ {e}")
    partes += ["", "Descripción para copiar:", "", descripcion.strip()]
    return "\n".join(partes)


def _telegram(cfg: dict, texto: str) -> str:
    token, chat = cfg.get("telegram_token"), cfg.get("telegram_chat_id")
    if not token or not chat:
        raise ErrorAviso("Faltan telegram_token o telegram_chat_id en secretos.toml")
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    # Telegram limita a 4096 caracteres por mensaje.
    trozos = [texto[i:i + 4000] for i in range(0, len(texto), 4000)] or [""]
    for t in trozos:
        try:
            r = requests.post(url, json={"chat_id": chat, "text": t, "disable_web_page_preview": True}, timeout=30)
        except requests.RequestException as e:
            raise ErrorAviso(f"Telegram no respondió: {type(e).__name__}") from None
        if r.status_code != 200 or not r.json().get("ok"):
            # No incluir la URL (contiene el token) en el error.
            raise ErrorAviso(f"Telegram rechazó el mensaje ({r.status_code}): {r.text[:200]}")
    return "telegram"


def _email(cfg: dict, asunto: str, texto: str) -> str:
    for k in ("email_usuario", "email_clave", "email_para"):
        if not cfg.get(k):
            raise ErrorAviso(f"Falta {k} para enviar correo")
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = asunto, cfg["email_usuario"], cfg["email_para"]
    m.set_content(texto)
    try:
        with smtplib.SMTP_SSL(cfg.get("email_smtp", "smtp.gmail.com"), int(cfg.get("email_puerto", 465)),
                              context=ssl.create_default_context(), timeout=30) as s:
            s.login(cfg["email_usuario"], cfg["email_clave"])
            s.send_message(m)
    except (smtplib.SMTPException, OSError) as e:
        raise ErrorAviso(f"Correo no enviado: {type(e).__name__}: {e}") from None
    return "email"


def _archivo(cfg: dict, texto: str, base: Path) -> str:
    p = Path(cfg.get("archivo") or base / "avisos.log")
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps({"fecha": datetime.now(timezone.utc).isoformat(), "texto": texto}, ensure_ascii=False) + "\n")
    return "archivo"


def enviar(cfg_aviso: dict, titulo: str, texto: str, base: Path) -> str:
    canal = cfg_aviso.get("canal", "telegram")
    if canal == "telegram":
        return _telegram(cfg_aviso, texto)
    if canal == "email":
        return _email(cfg_aviso, f"NVN listo para publicar: {titulo}", texto)
    if canal == "archivo":
        return _archivo(cfg_aviso, texto, base)
    raise ErrorAviso(f"Canal de aviso desconocido: {canal}")
