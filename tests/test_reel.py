"""Conexión con el kit REEL (reel.py / construir.py) usando un kit simulado que respeta su contrato."""
import json
import subprocess
import sys
import textwrap
import threading
import time

import pytest
from PIL import Image

from nvn import editorial, expediente as X, media, render
from nvn.render import ErrorRender

REEL_PY = '''
import re, subprocess, sys, pathlib
RAIZ = pathlib.Path(__file__).parent
cmd, nombre = sys.argv[1], sys.argv[2]
d = RAIZ / "proyectos" / nombre
if cmd == "preparar":
    assert "--reiniciar" in sys.argv
    audios = sorted((d / "audio").glob("*")); imgs = sorted((d / "imagenes").glob("*"))
    parr = [p for p in re.split(r"\\n\\s*\\n", (d / "guion.txt").read_text(encoding="utf-8")) if p.strip()]
    assert audios, "sin audio"
    assert len(imgs) == len(parr), f"{len(imgs)} imagenes y {len(parr)} parrafos"
    assert [i.stem for i in imgs] == [f"{n:02d}" for n in range(1, len(imgs) + 1)]
    (d / "proyecto.json").write_text("{}")
elif cmd == "render":
    assert (d / "proyecto.json").exists(), "falta preparar"
    (d / "salida").mkdir(exist_ok=True)
    a = sorted((d / "audio").glob("*"))[0]
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=540x960:r=30", "-i", str(a),
                    "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(d / "salida" / (nombre + ".mp4"))], check=True)
'''

CONSTRUIR_PY = '''
import json, os, subprocess, sys
guion, proj = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
g = json.load(open(guion, encoding="utf-8"))
nombre = os.path.splitext(os.path.basename(guion))[0]
voz = (g.get("audio") or {}).get("voz")
if voz:
    assert os.path.exists(os.path.join(os.path.dirname(guion), voz["archivo"])), "no está la voz " + voz["archivo"]
for f in g.get("escenario", {}).get("fotos", []):
    assert os.path.exists(os.path.join(os.path.dirname(guion), f["archivo"])), "no está la foto"
if os.environ.get("STUB_FALLA"):
    print("render: falló"); sys.exit(0)   # como el construir.py real: código 0 aunque falle
os.makedirs(os.path.join(proj, "out"), exist_ok=True)
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=540x960:r=30", "-f", "lavfi", "-i", "sine",
                "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", os.path.join(proj, "out", nombre + ".mp4")], check=True)
print("render: ok")
'''


@pytest.fixture
def reel(tmp_path):
    d = tmp_path / "REEL"
    (d / "nvn-kit" / "patio4" / "director").mkdir(parents=True)
    (d / "reel.py").write_text(REEL_PY, encoding="utf-8")
    (d / "nvn-kit" / "patio4" / "director" / "construir.py").write_text(CONSTRUIR_PY, encoding="utf-8")
    (d / "nvn-kit" / "patio4" / "director" / "GUION_FORMATO.md").write_text("# Formato del guion.json (director)\n", encoding="utf-8")
    (d / "nvn-kit" / "patio4" / "director" / "ejemplo_guion.json").write_text('{"meta": {"duracion": 15}}', encoding="utf-8")
    return d


def cfg(reel, **extra):
    c = {"motor": "reel", "reel_dir": str(reel), "python": sys.executable, "timeout_seg": 120, "ancho": 1080, "alto": 1920, "fps": 30}
    c.update(extra)
    return c


def caso(tmp_path, estilo="imagenes", n=4, director=False):
    d = tmp_path / "caso" / "NVN-0007"
    (d / "imagenes").mkdir(parents=True)
    (d / "audio").mkdir()
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=4",
                    "-c:a", "libmp3lame", str(d / "audio" / "narracion.mp3")], check=True)
    for i in range(n):
        Image.new("RGB", (1080, 1920), (40 * i, 20, 80)).save(d / "imagenes" / (f"e{i + 1:02d}.png" if i % 2 == 0 else f"e{i + 1:02d}.jpg"))
    exp = {"version": 1, "id": "NVN-0007", "titulo": "T", "estilo": estilo, "gancho": "g", "guion_voz": "uno dos tres cuatro",
           "remate": "r", "prompt_maestro": "p", "portada": {"texto": "x"}, "publicacion": {"titulo": "T", "descripcion": "D"},
           "escenas": [{"id": f"e{i + 1:02d}", "narracion": f"Frase número {i + 1} del relato.", "prompt_visual": "v"} for i in range(n)]}
    if director:
        (d / "director").mkdir()
        (d / "director" / "mapa.png").write_bytes(b"png")
        (d / "director" / "guion.json").write_text(json.dumps({
            "meta": {"duracion": 4}, "personajes": {"a": {}}, "audio": {"voz": {"archivo": "voz.mp3", "inicio": 0}},
            "escenario": {"tipo": "patio", "fotos": [{"archivo": "mapa.png", "pos": [0, 0]}]}}), encoding="utf-8")
        exp["director"] = "director/guion.json"
    return d, exp


def test_imagenes_usa_reel_py_con_un_parrafo_por_imagen(tmp_path, reel):
    d, exp = caso(tmp_path)
    out = render.renderizar(d, exp, tmp_path / "out" / "raw.mp4", cfg(reel))
    i = media.inspeccionar(out)
    assert i.tiene_video and i.tiene_audio
    proy = reel / "proyectos" / "NVN-0007"
    assert sorted(p.name for p in (proy / "imagenes").iterdir()) == ["01.png", "02.jpg", "03.png", "04.jpg"]
    assert (proy / "guion.txt").read_text(encoding="utf-8").count("\n\n") == 3
    # Reintento con una imagen cambiada: el proyecto se reconstruye desde cero.
    Image.new("RGB", (1080, 1920), (255, 0, 0)).save(d / "imagenes" / "e01.png")
    (proy / "imagenes" / "99.png").write_bytes(b"x")  # basura de un intento anterior
    render.renderizar(d, exp, tmp_path / "out" / "raw2.mp4", cfg(reel))
    assert not (proy / "imagenes" / "99.png").exists()


def test_voxel_con_director_prepara_voz_y_fotos_y_devuelve_el_video(tmp_path, reel):
    d, exp = caso(tmp_path, estilo="voxel", director=True)
    out = render.renderizar(d, exp, tmp_path / "out" / "raw.mp4", cfg(reel))
    assert media.inspeccionar(out).tiene_audio
    assert (reel / "proyectos" / "NVN-0007" / "_nvn" / "voz.mp3").exists()
    assert (reel / "proyectos" / "NVN-0007" / "_nvn" / "NVN-0007.json").exists()


def test_voxel_director_que_falla_en_silencio_se_detecta(tmp_path, reel, monkeypatch):
    monkeypatch.setenv("STUB_FALLA", "1")
    d, exp = caso(tmp_path, estilo="voxel", director=True)
    with pytest.raises(ErrorRender, match="no generó el video"):
        render.renderizar(d, exp, tmp_path / "out" / "raw.mp4", cfg(reel))


def test_voxel_sin_director_se_trata_como_imagenes(tmp_path, reel):
    d, exp = caso(tmp_path, estilo="voxel")
    out = render.renderizar(d, exp, tmp_path / "o.mp4", cfg(reel))
    assert out.exists() and (reel / "proyectos" / "NVN-0007" / "guion.txt").exists()


def test_voxel_de_fondo_usa_render_interno(tmp_path, reel):
    d, exp = caso(tmp_path, estilo="imagenes_voxel_fondo")
    Image.new("RGB", (1080, 1920), (0, 90, 40)).save(d / "imagenes" / "fondo_voxel.png")
    out = render.renderizar(d, exp, tmp_path / "o.mp4", cfg(reel))
    assert out.exists()
    assert not (reel / "proyectos").exists()  # no pasó por REEL


def test_errores_claros(tmp_path, reel):
    d, exp = caso(tmp_path)
    with pytest.raises(ErrorRender, match="reel_dir"):
        render.renderizar(d, exp, tmp_path / "o.mp4", cfg(reel, reel_dir=""))
    with pytest.raises(ErrorRender, match="reel.py"):
        render.renderizar(d, exp, tmp_path / "o.mp4", cfg(reel, reel_dir=str(tmp_path / "nada")))
    (d / "imagenes" / "e03.png").unlink()
    with pytest.raises(ErrorRender, match="e03"):
        render.renderizar(d, exp, tmp_path / "o.mp4", cfg(reel))


def test_materiales_con_director_no_exigen_imagenes(tmp_path):
    d, exp = caso(tmp_path, estilo="voxel", n=4)
    (d / "imagenes").rename(d / "x")
    exp["director"] = "director/guion.json"
    ok, falta = X.estado_materiales(d, exp)
    assert not ok and any("director" in f for f in falta)
    (d / "director").mkdir()
    (d / "director" / "guion.json").write_text("{}", encoding="utf-8")
    assert X.estado_materiales(d, exp) == (True, [])
    h1 = X.huella(d, exp)
    (d / "director" / "guion.json").write_text('{"a": 1}', encoding="utf-8")
    assert X.huella(d, exp) != h1  # cambiar el guion invalida el MP4 reutilizable


def test_brief_voxel_incluye_el_formato_del_director(tmp_path, reel):
    caso_dir = tmp_path / "c"
    caso_dir.mkdir()
    c = {"ID": "NVN-0007", "Estilo": "Voxel low poly", "Relato": "Un relato.", "Respuestas": ""}
    texto = editorial.brief(caso_dir, c, reel).read_text(encoding="utf-8")
    assert "Estilo voxel con el director de REEL" in texto and "Formato del guion.json (director)" in texto
    otro = editorial.brief(caso_dir, dict(c, Estilo="Imágenes"), reel).read_text(encoding="utf-8")
    assert "## Estilo voxel con el director de REEL" not in otro


def test_cancelar_corta_el_proceso_largo():
    ev = threading.Event()
    threading.Timer(1.2, ev.set).start()
    t0 = time.time()
    with pytest.raises(ErrorRender, match="cancelado"):
        render.correr_cancelable([sys.executable, "-c", "import time; time.sleep(60)"], cancelar=ev, timeout=120)
    assert time.time() - t0 < 10


def test_comando_propio_tiene_prioridad(tmp_path, reel):
    d, exp = caso(tmp_path)
    script = tmp_path / "mio.py"
    script.write_text(textwrap.dedent("""
        import shutil, sys
        shutil.copyfile(sys.argv[1], sys.argv[2])
    """), encoding="utf-8")
    base = tmp_path / "base.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=320x568:r=30", "-t", "1",
                    "-pix_fmt", "yuv420p", str(base)], check=True)
    out = render.renderizar(d, exp, tmp_path / "salida.mp4", cfg(reel, comando=[sys.executable, str(script), str(base), "{salida}"]))
    assert out.exists() and not (reel / "proyectos").exists()


def test_config_reel_escribe_en_la_seccion_render(tmp_path, reel, capsys):
    from nvn.cli import main
    cfgp = tmp_path / "config.toml"
    cfgp.write_text('[equipo]\nnombre = "pc"\ndatos_dir = "%s"\n\n[render]\nmotor = "interno"\nfps = 30\n\n[video]\npreset = "medium"\n'
                    % (tmp_path / "datos").as_posix(), encoding="utf-8")
    assert main(["--config", str(cfgp), "config-reel", str(reel)]) == 0
    from nvn import config as C
    c = C.cargar(cfgp)
    assert c["render"]["motor"] == "reel" and c["render"]["reel_dir"] == str(reel).replace("\\", "/")
    assert c["render"]["fps"] == 30 and c["video"]["preset"] == "medium"
    assert not cfgp.read_bytes().startswith(b"\xef\xbb\xbf")
    # carpeta equivocada: no escribe nada
    antes = cfgp.read_text(encoding="utf-8")
    assert main(["--config", str(cfgp), "config-reel", str(tmp_path / "nada")]) == 1
    assert cfgp.read_text(encoding="utf-8") == antes
    # sección sin las claves (instalación antigua): las agrega
    cfgp.write_text('[equipo]\nnombre = "pc"\ndatos_dir = "%s"\n[render]\nfps = 30\n' % (tmp_path / "datos").as_posix(), encoding="utf-8")
    assert main(["--config", str(cfgp), "config-reel", str(reel)]) == 0
    assert C.cargar(cfgp)["render"]["motor"] == "reel"
