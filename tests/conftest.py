import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))


@pytest.fixture
def cola_local(tmp_path):
    """Simulador de la cola (mismo Core.js que Apps Script) en un puerto libre."""
    drive_dir = tmp_path / "drive"
    drive_dir.mkdir()
    p = subprocess.Popen(["node", str(RAIZ / "tools" / "servidor_cola_local.js"), "--puerto", "0",
                          "--estado", str(tmp_path / "cola.json"), "--drive", str(drive_dir), "--token", "secreto"],
                         stdout=subprocess.PIPE, text=True)
    linea = p.stdout.readline()
    puerto = int(re.search(r":(\d+)", linea).group(1))
    yield {"url": f"http://127.0.0.1:{puerto}", "token": "secreto", "drive": drive_dir, "dir": tmp_path}
    p.terminate()
    p.wait(timeout=5)


def hacer_config(base: Path, equipo: str, cola: dict, **extra) -> Path:
    d = base / equipo
    d.mkdir(parents=True, exist_ok=True)
    cfg = textwrap.dedent(f"""
        [equipo]
        nombre = "{equipo}"
        datos_dir = "{(d / 'datos').as_posix()}"
        [cola]
        url = "{cola['url']}"
        token = "{cola['token']}"
        reserva_seg = {extra.get('reserva_seg', 60)}
        renovar_seg = {extra.get('renovar_seg', 20)}
        espera_seg = 1
        [drive]
        modo = "local"
        local_dir = "{cola['drive'].as_posix()}"
        [aviso]
        canal = "archivo"
        archivo = "{(base / 'avisos.log').as_posix()}"
        [video]
        preset = "veryfast"
        [render]
        fps = 30
        [editorial]
        comando = {extra.get('editorial', '""')}
    """)
    (d / "config.toml").write_text(cfg, encoding="utf-8")
    os.environ.pop("NVN_CONFIG", None)
    return d / "config.toml"
