"""Portada vertical NVN (portada.jpg).

- Si el caso ya tiene portada (portada.jpg/png/webp en la carpeta del caso o
  `portada.imagen` en expediente.json), se usa tal cual, solo normalizada a JPG 1080x1920.
- Si no, se toma un fotograma del video (o la imagen de una escena) y se aplica
  el título con la plantilla plantillas/nvn/portada.json.
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from . import media
from .config import RAIZ_PROYECTO

PLANTILLA = RAIZ_PROYECTO / "plantillas" / "nvn" / "portada.json"
NOMBRES_PORTADA = ("portada.jpg", "portada.jpeg", "portada.png", "portada.webp")


def plantilla() -> dict:
    return json.loads(PLANTILLA.read_text(encoding="utf-8"))


def _fuente(rutas: list[str], tamano: int, preferida: str = "") -> ImageFont.FreeTypeFont:
    for r in ([preferida] if preferida else []) + rutas:
        p = Path(r) if Path(r).is_absolute() else RAIZ_PROYECTO / r
        if p.exists():
            return ImageFont.truetype(str(p), tamano)
    return ImageFont.load_default(size=tamano)


def _llenar_vertical(img: Image.Image, w: int, h: int) -> Image.Image:
    return ImageOps.fit(img.convert("RGB"), (w, h), method=Image.LANCZOS, centering=(0.5, 0.4))


def portada_existente(caso_dir: Path, exp: dict | None) -> Path | None:
    if exp and (exp.get("portada") or {}).get("imagen"):
        p = caso_dir / exp["portada"]["imagen"]
        if p.exists():
            return p
    for n in NOMBRES_PORTADA:
        for d in (caso_dir, caso_dir / "portada"):
            if (d / n).exists():
                return d / n
    return None


def normalizar(origen: Path, salida: Path, w: int = 1080, h: int = 1920) -> Path:
    img = Image.open(origen)
    img = ImageOps.exif_transpose(img).convert("RGB")
    if img.size != (w, h):
        # Conserva la portada completa: si no es 9:16, se centra sobre su propia versión desenfocada.
        fondo = _llenar_vertical(img, w, h).filter(ImageFilter.GaussianBlur(30))
        frente = ImageOps.contain(img, (w, h), method=Image.LANCZOS)
        fondo.paste(frente, ((w - frente.width) // 2, (h - frente.height) // 2))
        img = fondo
    salida.parent.mkdir(parents=True, exist_ok=True)
    img.save(salida, "JPEG", quality=92, optimize=True, progressive=True)
    return salida


def _envolver(texto: str, f, ancho: float) -> list[str]:
    """Corte por ancho real en píxeles, equilibrando líneas para evitar palabras huérfanas."""
    palabras = texto.split()
    if not palabras:
        return [""]
    lineas, actual = [], []
    for p in palabras:
        prueba = " ".join(actual + [p])
        if actual and f.getlength(prueba) > ancho:
            lineas.append(" ".join(actual))
            actual = [p]
        else:
            actual.append(p)
    lineas.append(" ".join(actual))
    # Equilibrio: si la última línea quedó muy corta, baja palabras de la anterior.
    while len(lineas) > 1 and len(lineas[-1]) < len(lineas[-2]) / 2:
        prev = lineas[-2].split()
        if len(prev) < 2:
            break
        nueva = prev[-1] + " " + lineas[-1]
        if f.getlength(nueva) > ancho:
            break
        lineas[-2], lineas[-1] = " ".join(prev[:-1]), nueva
    return lineas


def componer(base: Path, titulo: str, salida: Path, fuente_pref: str = "") -> Path:
    t = plantilla()
    w, h = t["ancho"], t["alto"]
    img = _llenar_vertical(Image.open(base), w, h)
    # Oscurecer + degradado inferior para legibilidad.
    negro = Image.new("RGB", (w, h), (0, 0, 0))
    img = Image.blend(img, negro, t["oscurecer"])
    grad = Image.new("L", (1, h))
    ini = int(h * t["degradado_desde"])
    for y in range(h):
        a = 0 if y < ini else int(255 * t["degradado_opacidad"] * ((y - ini) / (h - ini)) ** 1.2)
        grad.putpixel((0, y), a)
    img = Image.composite(negro, img, grad.resize((w, h)))
    d = ImageDraw.Draw(img)

    tt = t["titulo"]
    texto = (titulo or "").strip()
    if tt.get("mayusculas"):
        texto = texto.upper()
    margen = tt["margen"]
    tam = tt["tamano"]
    while True:
        f = _fuente(t["fuentes"], tam, fuente_pref)
        lineas = _envolver(texto, f, w - 2 * margen)
        cabe = len(lineas) <= tt["max_lineas"] and all(f.getlength(l) <= w - 2 * margen for l in lineas)
        if cabe or tam <= tt["tamano_min"]:
            break
        tam -= 6
    lineas = lineas[: tt["max_lineas"]]
    alto_linea = int(tam * tt["interlineado"])
    y = tt["base_y"] - alto_linea * len(lineas)
    for l in lineas:
        lw = f.getlength(l)
        d.text(((w - lw) / 2, y), l, font=f, fill=t["color_texto"], stroke_width=3, stroke_fill="#000000")
        y += alto_linea

    fr = t["franja"]
    d.rectangle([(w - fr["ancho"]) / 2, fr["y"], (w + fr["ancho"]) / 2, fr["y"] + fr["alto"]], fill=t["color_acento"])
    m = t["marca"]
    fm = _fuente(t["fuentes"], m["tamano"], fuente_pref)
    marca = m["texto"]
    total = sum(fm.getlength(c) for c in marca) + m["espaciado"] * (len(marca) - 1)
    x = (w - total) / 2
    for c in marca:
        d.text((x, m["y"]), c, font=fm, fill=t["color_texto"])
        x += fm.getlength(c) + m["espaciado"]

    salida.parent.mkdir(parents=True, exist_ok=True)
    img.save(salida, "JPEG", quality=90, optimize=True, progressive=True)
    return salida


def generar(caso_dir: Path, exp: dict | None, video: Path | None, salida: Path, fuente_pref: str = "",
            segundo: float | None = None) -> tuple[Path, str]:
    """Devuelve (ruta, origen) con origen = 'existente' | 'fotograma' | 'escena'."""
    existente = portada_existente(caso_dir, exp)
    if existente:
        return normalizar(existente, salida), "existente"
    port = (exp or {}).get("portada") or {}
    titulo = port.get("texto") or (exp or {}).get("titulo") or ""
    if video and Path(video).exists():
        seg = segundo if segundo is not None else port.get("segundo")
        if seg is None:
            seg = min(1.5, max(0.0, media.duracion(video) * 0.1))
        tmp = salida.with_name("_fotograma_portada.jpg")
        media.extraer_fotograma(video, float(seg), tmp)
        try:
            return componer(tmp, titulo, salida, fuente_pref), "fotograma"
        finally:
            tmp.unlink(missing_ok=True)
    for esc in (exp or {}).get("escenas", []):
        img = esc.get("imagen")
        if img and (caso_dir / img).exists():
            return componer(caso_dir / img, titulo, salida, fuente_pref), "escena"
    raise media.ErrorMedia("No hay portada, video ni imagen de escena para generar la portada")
