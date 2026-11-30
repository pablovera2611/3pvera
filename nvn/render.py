"""Render del caso.

Prioridad:
  1. `video_existente` en expediente.json → se usa ese MP4 (casos ya renderizados).
  2. `render.comando` en la config → un comando propio. Se le pasan rutas absolutas
     mediante marcadores: {caso} {expediente} {salida} {estilo} {fps} {ancho} {alto} {audio}
  3. `render.motor = "reel"` → tu kit REEL (reel.py para imágenes, construir.py para
     el director voxel). Ver nvn/render_reel.py.
  4. Render interno de respaldo (FFmpeg + Pillow): imágenes con movimiento sobre la
     narración, en los tres estilos. Sirve para probar el circuito completo.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from . import expediente as X
from . import media

log = logging.getLogger("nvn.render")


class ErrorRender(Exception):
    pass


def renderizar(caso_dir: Path, exp: dict, salida: Path, cfg_render: dict, cancelar: threading.Event | None = None) -> Path:
    caso_dir, salida = Path(caso_dir).resolve(), Path(salida).resolve()
    salida.parent.mkdir(parents=True, exist_ok=True)
    ve = X.video_existente(caso_dir, exp)
    if ve:
        shutil.copyfile(ve, salida)
        return salida
    if cfg_render.get("comando"):
        return _externo(caso_dir, exp, salida, cfg_render, cancelar)
    if cfg_render.get("motor") == "reel":
        from . import render_reel

        return render_reel.renderizar(caso_dir, exp, salida, cfg_render, cancelar)
    return interno(caso_dir, exp, salida, cfg_render, cancelar)


def correr_cancelable(args, cwd=None, timeout: float = 3600, cancelar: threading.Event | None = None,
                      shell: bool = False, env: dict | None = None) -> str:
    """Ejecuta un comando largo. Se corta si `cancelar` se activa (reserva perdida) o vence `timeout`.

    Devuelve la salida combinada; lanza ErrorRender si falla.
    """
    p = subprocess.Popen(args, cwd=cwd, shell=shell, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace")
    lineas: list[str] = []

    def leer():
        for linea in p.stdout:
            lineas.append(linea)
            if len(lineas) > 600:
                del lineas[:300]

    th = threading.Thread(target=leer, daemon=True)
    th.start()
    ev = cancelar if cancelar is not None else threading.Event()
    transcurrido = 0.0
    while p.poll() is None:
        if ev.wait(1.0):
            p.kill()
            raise ErrorRender("Render cancelado: se perdió la reserva")
        transcurrido += 1.0
        if transcurrido > timeout:
            p.kill()
            raise ErrorRender(f"El render excedió {int(timeout)} s (sube render.timeout_seg si es normal)")
    th.join(timeout=5)
    salida = "".join(lineas)
    if p.returncode != 0:
        raise ErrorRender(f"El comando terminó con código {p.returncode}: {salida[-1200:]}")
    return salida


def _externo(caso_dir, exp, salida, cfg, cancelar):
    audio = X.audio_narracion(caso_dir, exp)
    marcas = {
        "caso": str(caso_dir), "expediente": str(caso_dir / X.NOMBRE), "salida": str(salida),
        "estilo": exp.get("estilo", ""), "fps": str(cfg.get("fps", 30)), "ancho": str(cfg.get("ancho", 1080)),
        "alto": str(cfg.get("alto", 1920)), "audio": str(audio or ""),
    }
    cmd = cfg["comando"]
    if isinstance(cmd, str):
        args, shell = cmd.format(**{k: f'"{v}"' for k, v in marcas.items()}), True
    else:
        args, shell = [str(a).format(**marcas) for a in cmd], False
    log.info("Render externo: %s", args)
    correr_cancelable(args, cwd=cfg.get("directorio") or None, timeout=float(cfg.get("timeout_seg", 3600)),
                      cancelar=cancelar, shell=shell)
    if not salida.exists() or salida.stat().st_size == 0:
        raise ErrorRender(f"El comando de render no generó {salida}")
    return salida


# ---------------------------------------------------------------- render interno

def _cubrir(img: Image.Image, w: int, h: int) -> Image.Image:
    return ImageOps.fit(img.convert("RGB"), (w, h), method=Image.LANCZOS)


def _componer(estilo: str, img: Path, fondo: Path | None, w: int, h: int) -> Image.Image:
    base = Image.open(img).convert("RGB")
    if estilo == "voxel":
        return _cubrir(base, w, h)
    if estilo == "imagenes_voxel_fondo" and fondo:
        lienzo = ImageEnhance.Brightness(_cubrir(Image.open(fondo), w, h)).enhance(0.75)
        frente = ImageOps.contain(base, (int(w * 0.9), int(h * 0.62)), method=Image.LANCZOS)
        borde = Image.new("RGB", (frente.width + 12, frente.height + 12), (12, 12, 14))
        borde.paste(frente, (6, 6))
        lienzo.paste(borde, ((w - borde.width) // 2, int(h * 0.42 - borde.height / 2)))
        return lienzo
    # imagenes: si ya es vertical, llena; si no, al frente sobre su versión desenfocada.
    if abs(base.width / base.height - w / h) < 0.08:
        return _cubrir(base, w, h)
    lienzo = ImageEnhance.Brightness(_cubrir(base, w, h).filter(ImageFilter.GaussianBlur(28))).enhance(0.55)
    frente = ImageOps.contain(base, (w, int(h * 0.7)), method=Image.LANCZOS)
    lienzo.paste(frente, ((w - frente.width) // 2, (h - frente.height) // 2))
    return lienzo


def _duraciones(escenas: list[dict], total: float) -> list[float]:
    fijas = [s.get("duracion_seg") for s in escenas]
    if all(isinstance(d, (int, float)) for d in fijas) and sum(fijas) > 0:
        k = total / sum(fijas)
        return [d * k for d in fijas]
    pesos = [max(1, len(s.get("narracion", ""))) for s in escenas]
    return [total * p / sum(pesos) for p in pesos]


def _movimiento(m: str, frames: int, w: int, h: int, fps: float) -> str:
    z_in = f"min(1+0.10*on/{frames},1.10)"
    z_out = f"max(1.10-0.10*on/{frames},1.0)"
    cx, cy = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if m == "alejar":
        z, x, y = z_out, cx, cy
    elif m == "paneo_izq":
        z, x, y = "1.10", f"(iw-iw/zoom)*(1-on/{frames})", cy
    elif m == "paneo_der":
        z, x, y = "1.10", f"(iw-iw/zoom)*on/{frames}", cy
    elif m == "fijo":
        z, x, y = "1.0", "0", "0"
    else:
        z, x, y = z_in, cx, cy
    return f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps={fps}"


def interno(caso_dir: Path, exp: dict, salida: Path, cfg: dict, cancelar: threading.Event | None = None) -> Path:
    w, h, fps = int(cfg.get("ancho", 1080)), int(cfg.get("alto", 1920)), float(cfg.get("fps", 30))
    escenas = exp.get("escenas") or []
    audio = X.audio_narracion(caso_dir, exp)
    if not audio:
        raise ErrorRender("Falta el audio de narración")
    total = media.duracion(audio) + 0.6
    durs = _duraciones(escenas, total)
    movs = ["acercar", "alejar", "paneo_der", "acercar", "paneo_izq", "alejar"]
    ff = shutil.which("ffmpeg") or "ffmpeg"
    with tempfile.TemporaryDirectory(prefix="nvn_render_") as tmp:
        tmp = Path(tmp)
        clips = []
        for i, (s, d) in enumerate(zip(escenas, durs)):
            if cancelar is not None and cancelar.is_set():
                raise ErrorRender("Render cancelado: se perdió la reserva")
            img = X.imagen_escena(caso_dir, s, i)
            if not img:
                raise ErrorRender(f"Falta la imagen de la escena {s.get('id')}")
            comp = _componer(exp.get("estilo", "imagenes"), img, X.fondo_voxel(caso_dir, exp, s), w, h)
            # Se amplía 2x antes de zoompan para evitar temblor en el movimiento.
            fotos = tmp / f"{i:03d}.png"
            comp.resize((w * 2, h * 2), Image.LANCZOS).save(fotos)
            frames = max(1, round(d * fps))
            clip = tmp / f"{i:03d}.mp4"
            vf = _movimiento(s.get("movimiento") or movs[i % len(movs)], frames, w, h, fps)
            vf += ",fade=t=in:st=0:d=0.25,format=yuv420p"
            media.ejecutar([ff, "-y", "-hide_banner", "-loop", "1", "-i", str(fotos), "-vf", vf, "-frames:v", str(frames),
                            "-r", f"{fps}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                            str(clip)])
            clips.append(clip)
        lista = tmp / "lista.txt"
        lista.write_text("".join(f"file '{c.as_posix()}'\n" for c in clips), encoding="utf-8")
        media.ejecutar([ff, "-y", "-hide_banner", "-f", "concat", "-safe", "0", "-i", str(lista), "-i", str(audio),
                        "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest",
                        "-movflags", "+faststart", str(salida)])
    return salida


__all__ = ["renderizar", "interno", "ErrorRender"]
