"""Adaptador al kit REEL de Pablo (reel.py y el director voxel construir.py).

No copia ni modifica el kit: lo ejecuta desde `render.reel_dir` (la carpeta REEL que trae
`reel.py` y `nvn-kit/`). Cada expediente usa su propia carpeta `REEL/proyectos/<ID>/` y se
reconstruye en cada intento, así que cambiar una imagen o el audio siempre se refleja.

Estilos:
  imagenes   → `python reel.py preparar <ID> --reiniciar` + `render <ID>`
               (un audio, una imagen por escena, un párrafo de guion por imagen, subtítulos).
  voxel      → si el expediente trae `director` (ruta a un guion.json del director):
               `python nvn-kit/patio4/director/construir.py guion.json <proyecto> --render`.
               Sin `director`, se trata como "imágenes" (imágenes voxel hechas con Gemini).
  imagenes_voxel_fondo → el kit no lo cubre: se usa el render interno de NVN.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import threading
import time
from pathlib import Path

from . import expediente as X
from .render import ErrorRender, correr_cancelable, interno

log = logging.getLogger("nvn.render_reel")

DIRECTOR_REL = Path("nvn-kit") / "patio4" / "director" / "construir.py"


def _reel_dir(cfg: dict) -> Path:
    d = cfg.get("reel_dir") or ""
    if not d:
        raise ErrorRender("Falta render.reel_dir en config.toml (la carpeta REEL con reel.py)")
    p = Path(os.path.expandvars(os.path.expanduser(d)))
    if not (p / "reel.py").exists():
        raise ErrorRender(f"No se encontró reel.py en {p}. Revisa render.reel_dir")
    return p


def _python(cfg: dict) -> str:
    return cfg.get("python") or sys.executable


def _env(cfg: dict) -> dict:
    env = dict(os.environ)
    env.update({str(k): str(v) for k, v in (cfg.get("env") or {}).items()})
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def _limpiar(d: Path, *nombres: str) -> None:
    for n in nombres:
        p = d / n
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.exists():
            p.unlink()


def usa_director(caso_dir: Path, exp: dict) -> Path | None:
    rel = exp.get("director")
    if not rel:
        return None
    p = Path(caso_dir) / rel
    return p if p.exists() else None


def renderizar(caso_dir: Path, exp: dict, salida: Path, cfg: dict, cancelar: threading.Event | None = None) -> Path:
    estilo = exp.get("estilo", "imagenes")
    if estilo == "imagenes_voxel_fondo":
        log.warning("El kit REEL no cubre 'imágenes + voxel de fondo': se usa el render interno de NVN")
        return interno(caso_dir, exp, salida, cfg, cancelar)
    reel = _reel_dir(cfg)
    if estilo == "voxel" and exp.get("director"):
        g = usa_director(caso_dir, exp)
        if not g:
            raise ErrorRender(f"El expediente apunta a {exp['director']} pero ese archivo no existe")
        return _voxel(caso_dir, exp, g, salida, cfg, reel, cancelar)
    return _imagenes(caso_dir, exp, salida, cfg, reel, cancelar)


def _imagenes(caso_dir: Path, exp: dict, salida: Path, cfg: dict, reel: Path, cancelar) -> Path:
    nombre = exp["id"]
    audio = X.audio_narracion(caso_dir, exp)
    if not audio:
        raise ErrorRender("Falta el audio de narración")
    escenas = exp["escenas"]
    proy = reel / "proyectos" / nombre
    proy.mkdir(parents=True, exist_ok=True)
    _limpiar(proy, "audio", "imagenes", "_trabajo", "salida", "proyecto.json", "guion.txt")
    (proy / "audio").mkdir()
    (proy / "imagenes").mkdir()
    shutil.copyfile(audio, proy / "audio" / f"01{audio.suffix.lower()}")
    parrafos = []
    for i, esc in enumerate(escenas):
        img = X.imagen_escena(caso_dir, esc, i)
        if not img:
            raise ErrorRender(f"Falta la imagen de la escena {esc.get('id')}")
        shutil.copyfile(img, proy / "imagenes" / f"{i + 1:02d}{img.suffix.lower()}")
        parrafos.append(" ".join(esc["narracion"].split()))
    # reel.py: un párrafo por imagen, separados por línea en blanco
    (proy / "guion.txt").write_text("\n\n".join(parrafos) + "\n", encoding="utf-8")

    py, env = _python(cfg), _env(cfg)
    timeout = float(cfg.get("timeout_seg", 3600))
    log.info("reel.py preparar %s", nombre)
    correr_cancelable([py, "reel.py", "preparar", nombre, "--reiniciar"], cwd=reel, timeout=timeout, cancelar=cancelar, env=env)
    log.info("reel.py render %s", nombre)
    correr_cancelable([py, "reel.py", "render", nombre], cwd=reel, timeout=timeout, cancelar=cancelar, env=env)
    mp4 = proy / "salida" / f"{nombre}.mp4"
    if not mp4.exists() or mp4.stat().st_size == 0:
        raise ErrorRender(f"reel.py no generó {mp4}")
    shutil.copyfile(mp4, salida)
    return salida


def _voxel(caso_dir: Path, exp: dict, guion: Path, salida: Path, cfg: dict, reel: Path, cancelar) -> Path:
    nombre = exp["id"]
    construir = reel / DIRECTOR_REL
    if not construir.exists():
        raise ErrorRender(f"No se encontró el director en {construir}")
    proy = reel / "proyectos" / nombre
    trabajo = proy / "_nvn"  # guion + insumos; construir.py toma el nombre del reel del nombre del .json
    shutil.rmtree(trabajo, ignore_errors=True)
    trabajo.mkdir(parents=True, exist_ok=True)
    g = json.loads(guion.read_text(encoding="utf-8-sig"))
    audio = X.audio_narracion(caso_dir, exp)
    if audio and isinstance(g.get("audio"), dict) and isinstance(g["audio"].get("voz"), dict):
        shutil.copyfile(audio, trabajo / f"voz{audio.suffix.lower()}")
        g["audio"]["voz"]["archivo"] = f"voz{audio.suffix.lower()}"
    # archivos que el guion referencia con ruta relativa a su carpeta
    refs = list(g.get("archivos", [])) + [f["archivo"] for f in g.get("escenario", {}).get("fotos", [])]
    for f in refs:
        if not X._ruta_relativa_segura(f):
            raise ErrorRender(f"El guion del director usa una ruta no permitida: {f}")
        for base in (guion.parent, caso_dir / "imagenes", caso_dir):
            if (base / f).exists():
                (trabajo / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(base / f, trabajo / f)
                break
        else:
            raise ErrorRender(f"El guion del director referencia {f}, que no está en el caso")
    guion_trabajo = trabajo / f"{nombre}.json"
    guion_trabajo.write_text(json.dumps(g, ensure_ascii=False, indent=1), encoding="utf-8")
    out = proy / "out" / f"{nombre}.mp4"
    _limpiar(proy, "out")  # construir.py termina con código 0 aunque el render falle: se comprueba el archivo

    py, env = _python(cfg), _env(cfg)
    inicio = time.time()
    log.info("construir.py %s --render (HyperFrames: puede tardar 20-40 min)", nombre)
    texto = correr_cancelable([py, str(construir), str(guion_trabajo), str(proy), "--render"], cwd=reel,
                              timeout=float(cfg.get("timeout_seg", 3600)), cancelar=cancelar, env=env)
    if not out.exists() or out.stat().st_size == 0 or out.stat().st_mtime < inicio - 5:
        raise ErrorRender("El director no generó el video: " + texto[-800:])
    shutil.copyfile(out, salida)
    return salida
