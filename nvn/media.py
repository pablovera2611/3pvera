"""Inspección, ajuste de peso y validación de MP4 con FFmpeg.

Regla de entrega: cada MP4 publicable pesa como máximo `video.max_bytes`
(100.000.000 bytes) y se apunta a `video.objetivo_bytes` (95.000.000).
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("nvn.media")


class ErrorMedia(Exception):
    pass


def _bin(nombre: str) -> str:
    ruta = shutil.which(nombre)
    if not ruta:
        raise ErrorMedia(f"No se encontró {nombre}. Instala FFmpeg (ver docs/INSTALACION.md).")
    return ruta


def ejecutar(cmd: list[str], cwd: str | None = None, timeout: int | None = None) -> subprocess.CompletedProcess:
    log.debug("$ %s", " ".join(cmd))
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if r.returncode != 0:
        raise ErrorMedia(f"{Path(cmd[0]).name} falló ({r.returncode}): {r.stderr.strip()[-1500:]}")
    return r


@dataclass
class Info:
    ruta: Path
    bytes: int
    duracion: float
    ancho: int = 0
    alto: int = 0
    fps: str = ""
    vcodec: str = ""
    pix_fmt: str = ""
    acodec: str = ""
    abitrate: int = 0
    formato: str = ""
    streams: list = field(default_factory=list)

    @property
    def tiene_video(self) -> bool:
        return bool(self.vcodec)

    @property
    def tiene_audio(self) -> bool:
        return bool(self.acodec)


def inspeccionar(ruta: str | os.PathLike) -> Info:
    ruta = Path(ruta)
    if not ruta.exists():
        raise ErrorMedia(f"No existe {ruta}")
    r = ejecutar([_bin("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(ruta)])
    d = json.loads(r.stdout or "{}")
    fmt = d.get("format", {})
    info = Info(ruta=ruta, bytes=ruta.stat().st_size, duracion=float(fmt.get("duration") or 0),
                formato=fmt.get("format_name", ""), streams=d.get("streams", []))
    for s in info.streams:
        if s.get("codec_type") == "video" and not info.vcodec and s.get("disposition", {}).get("attached_pic") != 1:
            info.vcodec = s.get("codec_name", "")
            info.ancho, info.alto = int(s.get("width") or 0), int(s.get("height") or 0)
            info.fps = s.get("r_frame_rate") or s.get("avg_frame_rate") or ""
            info.pix_fmt = s.get("pix_fmt", "")
            if not info.duracion and s.get("duration"):
                info.duracion = float(s["duration"])
        elif s.get("codec_type") == "audio" and not info.acodec:
            info.acodec = s.get("codec_name", "")
            info.abitrate = int(s.get("bit_rate") or 0)
    return info


def duracion(ruta) -> float:
    return inspeccionar(ruta).duracion


def _es_entregable(i: Info) -> bool:
    return i.vcodec == "h264" and i.acodec == "aac" and i.pix_fmt in ("yuv420p", "yuvj420p") and "mp4" in i.formato


def validar(ruta, max_bytes: int = 100_000_000, decodificar: bool = True) -> Info:
    """Valida que el MP4 sea legible, tenga video H.264 y audio AAC, y no exceda max_bytes."""
    i = inspeccionar(ruta)
    problemas = []
    if "mp4" not in i.formato:
        problemas.append(f"contenedor {i.formato!r} no es MP4")
    if not i.tiene_video:
        problemas.append("no tiene pista de video")
    elif i.vcodec != "h264":
        problemas.append(f"video {i.vcodec} (se requiere H.264)")
    if not i.tiene_audio:
        problemas.append("no tiene pista de audio")
    elif i.acodec != "aac":
        problemas.append(f"audio {i.acodec} (se requiere AAC)")
    if i.duracion <= 0:
        problemas.append("duración inválida")
    if i.bytes > max_bytes:
        problemas.append(f"pesa {i.bytes:,} bytes (máximo {max_bytes:,})".replace(",", "."))
    if not problemas and decodificar:
        r = subprocess.run([_bin("ffmpeg"), "-v", "error", "-xerror", "-i", str(i.ruta), "-f", "null", "-"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            problemas.append("no se puede decodificar: " + r.stderr.strip()[-300:])
    if problemas:
        raise ErrorMedia(f"{Path(ruta).name}: " + "; ".join(problemas))
    return i


@dataclass
class ResultadoAjuste:
    ruta: Path
    bytes: int
    ancho: int
    alto: int
    recodificado: bool
    pasadas: int
    reducido_720: bool
    nota: str = ""

    @property
    def resolucion(self) -> str:
        return f"{self.ancho}x{self.alto}"


def _filtro_escala(i: Info, ancho: int, alto: int) -> list[str]:
    if (i.ancho, i.alto) == (ancho, alto):
        return []
    return ["-vf", f"scale={ancho}:{alto}:force_original_aspect_ratio=decrease:flags=lanczos,"
                   f"pad={ancho}:{alto}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"]


def _dos_pasadas(src: Info, dst: Path, vbps: int, abps: int, ancho: int, alto: int, preset: str, hilos: int) -> None:
    ff = _bin("ffmpeg")
    with tempfile.TemporaryDirectory(prefix="nvn2p_") as tmp:
        plog = os.path.join(tmp, "pase")
        comun = ["-c:v", "libx264", "-preset", preset, "-b:v", str(vbps), "-pix_fmt", "yuv420p",
                 "-profile:v", "high", "-threads", str(hilos)] + _filtro_escala(src, ancho, alto)
        ejecutar([ff, "-y", "-hide_banner", "-i", str(src.ruta), *comun, "-pass", "1", "-passlogfile", plog,
                  "-an", "-f", "mp4", os.devnull], cwd=tmp)
        audio = ["-c:a", "aac", "-b:a", str(abps), "-ac", "2"] if src.tiene_audio else ["-an"]
        ejecutar([ff, "-y", "-hide_banner", "-i", str(src.ruta), *comun, "-pass", "2", "-passlogfile", plog,
                  *audio, "-movflags", "+faststart", str(dst)], cwd=tmp)


def ajustar_peso(origen, destino, cfg_video: dict, alto_base: int = 1920, ancho_base: int = 1080) -> ResultadoAjuste:
    """Deja `destino` como MP4 H.264/AAC que no supera max_bytes, apuntando a objetivo_bytes.

    1. Si ya es H.264/AAC/yuv420p y pesa <= objetivo: solo reempaqueta con faststart.
    2. Si no: dos pasadas a 1080x1920 con bitrate = (objetivo*8/duración) - audio - margen.
    3. Si aun así supera el máximo, reduce el bitrate y repite.
    4. Si el bitrate necesario queda bajo el mínimo razonable para 1080, último recurso 720x1280.
    """
    origen, destino = Path(origen), Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    maximo = int(cfg_video.get("max_bytes", 100_000_000))
    objetivo = min(int(cfg_video.get("objetivo_bytes", 95_000_000)), maximo)
    abps = int(cfg_video.get("audio_kbps", 128)) * 1000
    min_1080 = int(cfg_video.get("min_kbps_1080", 1500)) * 1000
    preset = cfg_video.get("preset", "medium")
    hilos = int(cfg_video.get("hilos", 0))
    src = inspeccionar(origen)
    if not src.tiene_video:
        raise ErrorMedia("El render no tiene pista de video")
    if src.duracion <= 0:
        raise ErrorMedia("No se pudo leer la duración del render")

    tmp = destino.with_suffix(".tmp.mp4")
    if _es_entregable(src) and src.bytes <= objetivo and src.alto <= alto_base:
        ejecutar([_bin("ffmpeg"), "-y", "-hide_banner", "-i", str(origen), "-map", "0", "-c", "copy",
                  "-movflags", "+faststart", str(tmp)])
        os.replace(tmp, destino)
        b = destino.stat().st_size
        if b <= maximo:
            return ResultadoAjuste(destino, b, src.ancho, src.alto, False, 0, False, "sin recodificar")

    # Resolución de trabajo: la del proyecto (o menor si el render ya es menor).
    ancho, alto = (ancho_base, alto_base) if src.alto >= alto_base else (src.ancho, src.alto)
    candidatos = [(ancho, alto)]
    if alto > 1280:
        candidatos.append((720, 1280))
    pasadas = 0
    margen_contenedor = 0.015
    for k, (w, h) in enumerate(candidatos):
        total_bps = objetivo * 8 / src.duracion
        a = abps if total_bps > 4 * abps else max(64_000, int(total_bps * 0.12))
        vbps = int(total_bps * (1 - margen_contenedor) - a)
        if h >= 1920 and vbps < min_1080 and k + 1 < len(candidatos):
            log.warning("Bitrate %d kbps insuficiente para %dx%d; se pasa a 720x1280", vbps // 1000, w, h)
            continue
        for _ in range(4):
            if vbps < 150_000:
                break
            _dos_pasadas(src, tmp, vbps, a, w, h, preset, hilos)
            pasadas += 2
            b = tmp.stat().st_size
            log.info("Ajuste %dx%d a %d kbps → %s bytes", w, h, vbps // 1000, f"{b:,}")
            if b <= maximo:
                os.replace(tmp, destino)
                nota = "" if h >= alto_base else "reducido a 720x1280 por peso (último recurso)"
                return ResultadoAjuste(destino, b, w, h, True, pasadas, h < alto_base and alto_base >= 1920, nota)
            # Excedió: recalcula a partir de los bytes reales.
            vbps = int(vbps * (objetivo / b) * 0.97)
    if tmp.exists():
        tmp.unlink()
    raise ErrorMedia(f"No se logró dejar el video bajo {maximo:,} bytes".replace(",", "."))


def extraer_fotograma(video, segundo: float, salida) -> Path:
    salida = Path(salida)
    salida.parent.mkdir(parents=True, exist_ok=True)
    ejecutar([_bin("ffmpeg"), "-y", "-hide_banner", "-ss", f"{max(0.0, segundo):.3f}", "-i", str(video),
              "-frames:v", "1", "-q:v", "2", str(salida)])
    if not salida.exists():
        raise ErrorMedia("No se pudo extraer el fotograma de portada")
    return salida


def fps_racional(fps: str) -> float:
    try:
        n, d = fps.split("/")
        return float(n) / float(d)
    except Exception:
        return 0.0


def bitrate_kbps(i: Info) -> int:
    return int(i.bytes * 8 / i.duracion / 1000) if i.duracion else 0


__all__ = ["ErrorMedia", "Info", "inspeccionar", "validar", "ajustar_peso", "extraer_fotograma", "duracion",
           "ResultadoAjuste", "fps_racional", "bitrate_kbps"]
