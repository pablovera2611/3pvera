"""Expediente: salida estructurada común entre la preparación editorial y el render.

Cualquier herramienta (Antigravity, Claude Code, Codex o a mano) produce el mismo
`expediente.json` dentro de la carpeta del caso. Todas las rutas son relativas a
esa carpeta, para que el caso se abra igual en cualquier computador.

Estructura de la carpeta de un caso:
    NVN-0007/
      expediente.json        ← salida estructurada (ver plantillas/nvn/expediente.schema.json)
      relato_original.md     ← texto original y referencias (privado)
      brief_editorial.md     ← instrucciones + relato para la herramienta editorial
      guion_voz.txt          ← listo para ElevenLabs
      prompts.md             ← prompt maestro + prompts por escena
      descripcion.txt        ← título + descripción para copiar
      portada_texto.txt
      audio/narracion.mp3    ← ElevenLabs o manual
      imagenes/e01.png ...   ← Gemini / Antigravity (nombre = id de escena)
      portada.jpg            ← opcional: si existe, se usa tal cual
      render/                ← local, no se sincroniza
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

ESTILOS = {
    "Imágenes": "imagenes",
    "Imágenes + voxel de fondo": "imagenes_voxel_fondo",
    "Voxel low poly": "voxel",
}
ESTILOS_INV = {v: k for k, v in ESTILOS.items()}
TIPOS_HECHO = ("testimonio", "coincidencia", "verificado")
EXT_IMAGEN = (".png", ".jpg", ".jpeg", ".webp")
EXT_AUDIO = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")
NOMBRE = "expediente.json"


class ErrorExpediente(Exception):
    pass


def cargar(caso_dir: Path) -> dict | None:
    p = Path(caso_dir) / NOMBRE
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise ErrorExpediente(f"expediente.json no es JSON válido: {e}") from e


def guardar(caso_dir: Path, exp: dict) -> Path:
    p = Path(caso_dir) / NOMBRE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(exp, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    return p


def estilo_clave(valor: str) -> str:
    if valor in ESTILOS:
        return ESTILOS[valor]
    if valor in ESTILOS_INV:
        return valor
    raise ErrorExpediente(f"Estilo desconocido: {valor!r}")


def _ruta_relativa_segura(v: str) -> bool:
    p = Path(v)
    return not p.is_absolute() and ".." not in p.parts and not re.match(r"^[A-Za-z]:", v)


def validar(exp: dict) -> list[str]:
    """Devuelve la lista de problemas (vacía si es válido)."""
    e: list[str] = []

    def req(obj, clave, tipo, donde=""):
        v = obj.get(clave) if isinstance(obj, dict) else None
        if not isinstance(v, tipo) or (isinstance(v, (str, list)) and not v):
            e.append(f"Falta {donde}{clave}")
            return None
        return v

    if not isinstance(exp, dict):
        return ["El expediente debe ser un objeto JSON"]
    req(exp, "id", str)
    req(exp, "titulo", str)
    est = req(exp, "estilo", str)
    if est and est not in ESTILOS_INV:
        e.append(f"estilo debe ser uno de {sorted(ESTILOS_INV)}")
    req(exp, "gancho", str)
    req(exp, "guion_voz", str)
    req(exp, "remate", str)
    req(exp, "prompt_maestro", str)
    esc = req(exp, "escenas", list)
    ids = set()
    for i, s in enumerate(esc or []):
        d = f"escenas[{i}]."
        sid = req(s, "id", str, d)
        if sid:
            if sid in ids:
                e.append(f"id de escena repetido: {sid}")
            ids.add(sid)
        req(s, "narracion", str, d)
        req(s, "prompt_visual", str, d)
        for k in ("imagen", "fondo"):
            if isinstance(s, dict) and s.get(k) and not _ruta_relativa_segura(s[k]):
                e.append(f"{d}{k} debe ser una ruta relativa dentro del caso")
        dur = s.get("duracion_seg") if isinstance(s, dict) else None
        if dur is not None and not (isinstance(dur, (int, float)) and 0.5 <= dur <= 30):
            e.append(f"{d}duracion_seg fuera de rango (0.5–30)")
    if esc is not None and len(esc) < 3:
        e.append("Se esperan al menos 3 escenas (cambios visuales frecuentes)")
    pub = req(exp, "publicacion", dict)
    if pub:
        req(pub, "titulo", str, "publicacion.")
        req(pub, "descripcion", str, "publicacion.")
    port = req(exp, "portada", dict)
    if port:
        req(port, "texto", str, "portada.")
    hechos = exp.get("hechos", [])
    if not isinstance(hechos, list):
        e.append("hechos debe ser una lista")
    else:
        for i, h in enumerate(hechos):
            if not isinstance(h, dict) or h.get("tipo") not in TIPOS_HECHO:
                e.append(f"hechos[{i}].tipo debe ser testimonio, coincidencia o verificado")
            elif h["tipo"] == "verificado" and not h.get("respaldo"):
                e.append(f"hechos[{i}] marcado como verificado sin respaldo")
    if exp.get("director") and not _ruta_relativa_segura(exp["director"]):
        e.append("director debe ser una ruta relativa dentro del caso")
    audio = exp.get("audio") or {}
    if audio.get("archivo") and not _ruta_relativa_segura(audio["archivo"]):
        e.append("audio.archivo debe ser una ruta relativa dentro del caso")
    return e


def _buscar(dirp: Path, exts: tuple, patrones: list[str]) -> Path | None:
    if not dirp.exists():
        return None
    archivos = sorted(p for p in dirp.iterdir() if p.is_file() and p.suffix.lower() in exts)
    for pat in patrones:
        rx = re.compile(pat, re.I)
        for p in archivos:
            if rx.fullmatch(p.stem):
                return p
    return None


def imagen_escena(caso_dir: Path, escena: dict, indice: int) -> Path | None:
    if escena.get("imagen") and (caso_dir / escena["imagen"]).exists():
        return caso_dir / escena["imagen"]
    n = indice + 1
    return _buscar(caso_dir / "imagenes", EXT_IMAGEN,
                   [re.escape(escena.get("id", "")),
                    rf"(.*[_\- ])?(escena|esc|e|img|imagen|plano|p)?[_\- ]?\(?0*{n}\)?",
                    rf"0*{n}[_\- ].*"])


def fondo_voxel(caso_dir: Path, exp: dict, escena: dict | None = None) -> Path | None:
    for v in ((escena or {}).get("fondo"), exp.get("fondo_voxel")):
        if v and (caso_dir / v).exists():
            return caso_dir / v
    return _buscar(caso_dir / "imagenes", EXT_IMAGEN, [r"fondo([_\- ]?voxel)?.*", r"voxel[_\- ]?fondo.*"])


def audio_narracion(caso_dir: Path, exp: dict) -> Path | None:
    a = (exp.get("audio") or {}).get("archivo")
    if a and (caso_dir / a).exists():
        return caso_dir / a
    return _buscar(caso_dir / "audio", EXT_AUDIO, [r"narraci[oó]n.*", r"voz.*", r"audio.*", r".*"])


def video_existente(caso_dir: Path, exp: dict) -> Path | None:
    v = exp.get("video_existente")
    return caso_dir / v if v and (caso_dir / v).exists() else None


def estado_materiales(caso_dir: Path, exp: dict | None) -> tuple[bool, list[str]]:
    """(completo, faltantes) para pasar a 'Lista para render'."""
    caso_dir = Path(caso_dir)
    if exp is None:
        return False, ["guion (expediente.json)"]
    problemas = validar(exp) if not exp.get("video_existente") else []
    if problemas:
        return False, ["expediente.json válido: " + "; ".join(problemas[:3])]
    if video_existente(caso_dir, exp):
        return True, []
    falta = []
    if not audio_narracion(caso_dir, exp):
        falta.append("audio (audio/narracion.mp3)")
    if exp.get("director"):
        # Voxel con el director de REEL: no hacen falta imágenes por escena, sí su guion.json.
        if not (caso_dir / exp["director"]).exists():
            falta.append(f"guion del director ({exp['director']})")
        return not falta, falta
    sin_img = [s["id"] for i, s in enumerate(exp["escenas"]) if not imagen_escena(caso_dir, s, i)]
    if sin_img:
        falta.append(f"imágenes {len(exp['escenas']) - len(sin_img)}/{len(exp['escenas'])} (faltan {', '.join(sin_img[:6])})")
    if exp.get("estilo") == "imagenes_voxel_fondo" and not fondo_voxel(caso_dir, exp):
        falta.append("fondo voxel (imagenes/fondo_voxel.png)")
    return not falta, falta


def huella(caso_dir: Path, exp: dict) -> str:
    """Huella de los insumos del render: si no cambia, el MP4 final se reutiliza."""
    h = hashlib.sha256()
    h.update(json.dumps({k: exp.get(k) for k in ("estilo", "escenas", "formato", "video_existente", "guion_voz", "director")},
                        sort_keys=True, ensure_ascii=False).encode())
    archivos = []
    if video_existente(caso_dir, exp):
        archivos.append(video_existente(caso_dir, exp))
    else:
        a = audio_narracion(caso_dir, exp)
        if a:
            archivos.append(a)
        for i, s in enumerate(exp.get("escenas", [])):
            p = imagen_escena(caso_dir, s, i)
            if p:
                archivos.append(p)
        f = fondo_voxel(caso_dir, exp)
        if f:
            archivos.append(f)
    if exp.get("director") and (caso_dir / exp["director"]).exists():
        archivos.append(caso_dir / exp["director"])
    for p in archivos:
        st = p.stat()
        h.update(f"{p.relative_to(caso_dir).as_posix()}|{st.st_size}".encode())
        with open(p, "rb") as fh:
            h.update(hashlib.sha256(fh.read(1 << 20)).digest())
    return h.hexdigest()[:16]


# ---------------------------------------------------------------- textos derivados

def texto_descripcion(exp: dict) -> str:
    pub = exp.get("publicacion") or {}
    partes = [pub.get("titulo", exp.get("titulo", "")).strip(), "", pub.get("descripcion", "").strip()]
    if pub.get("llamado"):
        partes += ["", pub["llamado"].strip()]
    tags = pub.get("hashtags") or []
    if tags:
        partes += ["", " ".join(t if t.startswith("#") else "#" + t for t in tags)]
    return "\n".join(partes).strip() + "\n"


def texto_prompts(exp: dict) -> str:
    lineas = [f"# {exp.get('titulo', '')} — prompts visuales", "", f"Estilo: {ESTILOS_INV.get(exp.get('estilo'), exp.get('estilo'))}",
              "", "## Prompt maestro", "", exp.get("prompt_maestro", ""), "", "## Escenas", ""]
    for i, s in enumerate(exp.get("escenas", [])):
        lineas += [f"### {s.get('id')} — guardar como imagenes/{s.get('id')}.png",
                   f"Narración: «{s.get('narracion', '')}»", "", s.get("prompt_visual", ""), ""]
        if s.get("relacion"):
            lineas += [f"Relación con la narración: {s['relacion']}", ""]
    return "\n".join(lineas)


def escribir_derivados(caso_dir: Path, exp: dict) -> list[Path]:
    caso_dir = Path(caso_dir)
    salidas = {
        "guion_voz.txt": exp.get("guion_voz", "").strip() + "\n",
        "prompts.md": texto_prompts(exp),
        "descripcion.txt": texto_descripcion(exp),
        "portada_texto.txt": ((exp.get("portada") or {}).get("texto", "")).strip() + "\n",
    }
    out = []
    for n, t in salidas.items():
        p = caso_dir / n
        p.write_text(t, encoding="utf-8")
        out.append(p)
    return out


# ---------------------------------------------------------------- anonimato

RX_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
RX_FONO = re.compile(r"(\+?56\s?)?9[\s.-]?\d{4}[\s.-]?\d{4}")
RX_ARROBA = re.compile(r"(?<![\w.])@[A-Za-z0-9_.]{3,}")


def alertas_anonimato(textos: list[str], autores: list[str]) -> list[str]:
    alertas = []
    todo = "\n".join(t for t in textos if t)
    for a in {a.strip() for a in autores if a and len(a.strip()) >= 3}:
        if re.search(r"(?<!\w)" + re.escape(a) + r"(?!\w)", todo, re.I):
            alertas.append(f"Aparece el nombre/usuario de un autor: {a}")
    if RX_EMAIL.search(todo):
        alertas.append("Aparece un correo electrónico")
    if RX_FONO.search(todo):
        alertas.append("Aparece un número de teléfono")
    m = RX_ARROBA.search(todo)
    if m and "@nadievionada" not in m.group(0).lower():
        alertas.append(f"Aparece un usuario de red social: {m.group(0)}")
    return alertas
