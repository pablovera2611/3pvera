"""Límite obligatorio de 100.000.000 bytes por MP4 entregable."""
import subprocess

import pytest

from nvn import media, portada

MAX = 100_000_000
CFG = {"max_bytes": MAX, "objetivo_bytes": 95_000_000, "audio_kbps": 128, "min_kbps_1080": 1500,
       "preset": "veryfast", "hilos": 0, "validar_decodificacion": True}


def _generar(ruta, seg, w=1080, h=1920, vbitrate="20M", fps=30, vcodec="libx264", acodec="aac"):
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:r={fps},noise=alls=70:allf=t+u",
        "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000",
        "-t", str(seg), "-c:v", vcodec, "-preset", "ultrafast", "-b:v", vbitrate, "-maxrate", vbitrate,
        "-bufsize", "4M", "-pix_fmt", "yuv420p", "-c:a", acodec, "-shortest", str(ruta)], check=True)
    return ruta


@pytest.fixture(scope="module")
def pesado(tmp_path_factory):
    p = tmp_path_factory.mktemp("v") / "render_pesado.mp4"
    _generar(p, 48, vbitrate="22M")
    return p


def test_mp4_sobre_el_limite_queda_bajo_100mb(pesado, tmp_path):
    antes = pesado.stat().st_size
    assert antes > MAX, f"el video de prueba debe superar el límite ({antes})"
    r = media.ajustar_peso(pesado, tmp_path / "final.mp4", CFG)
    despues = (tmp_path / "final.mp4").stat().st_size
    assert despues == r.bytes
    assert despues <= MAX
    assert despues <= 95_000_000 * 1.02  # apunta al objetivo
    assert r.recodificado and r.pasadas >= 2
    assert r.resolucion == "1080x1920"
    i = media.validar(r.ruta, MAX)
    assert i.vcodec == "h264" and i.acodec == "aac"
    assert media.fps_racional(i.fps) == pytest.approx(30, abs=0.01)  # conserva fps
    print(f"\n  {antes:,} bytes → {despues:,} bytes")


def test_bitrate_insuficiente_para_1080_baja_a_720(tmp_path):
    # Simula un video largo: objetivo diminuto para forzar el último recurso.
    src = _generar(tmp_path / "largo.mp4", 6, vbitrate="8M")
    cfg = dict(CFG, max_bytes=900_000, objetivo_bytes=850_000)
    r = media.ajustar_peso(src, tmp_path / "f.mp4", cfg)
    assert r.bytes <= 900_000
    assert r.resolucion == "720x1280" and r.reducido_720 and "720" in r.nota


def test_mp4_liviano_y_compatible_no_se_recodifica(tmp_path):
    src = _generar(tmp_path / "ok.mp4", 3, vbitrate="2M")
    r = media.ajustar_peso(src, tmp_path / "f.mp4", CFG)
    assert not r.recodificado and r.bytes <= MAX


def test_codec_no_compatible_se_convierte_a_h264_aac(tmp_path):
    src = tmp_path / "hevc.mkv"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=540x960:r=25",
                    "-f", "lavfi", "-i", "sine", "-t", "3", "-c:v", "mpeg4", "-c:a", "libopus", str(src)], check=True)
    r = media.ajustar_peso(src, tmp_path / "f.mp4", CFG, alto_base=1920, ancho_base=1080)
    i = media.validar(r.ruta, MAX)
    assert (i.vcodec, i.acodec) == ("h264", "aac")
    assert media.fps_racional(i.fps) == pytest.approx(25, abs=0.01)


def test_validacion_rechaza_sin_audio_y_sobrepeso(tmp_path):
    sin_audio = tmp_path / "mudo.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=320x568:r=30", "-t", "1",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(sin_audio)], check=True)
    with pytest.raises(media.ErrorMedia, match="audio"):
        media.validar(sin_audio, MAX)
    con = _generar(tmp_path / "x.mp4", 2, w=320, h=568, vbitrate="1M")
    with pytest.raises(media.ErrorMedia, match="máximo"):
        media.validar(con, 1000)
    roto = tmp_path / "roto.mp4"
    roto.write_bytes(con.read_bytes()[: con.stat().st_size // 3])
    with pytest.raises(media.ErrorMedia):
        media.validar(roto, MAX)


def test_portada_generada_desde_fotograma_y_existente(tmp_path):
    v = _generar(tmp_path / "v.mp4", 2, w=540, h=960, vbitrate="1M")
    exp = {"titulo": "La familia de la fogata", "portada": {"texto": "¿Con quién estuvo hablando?"}}
    p, origen = portada.generar(tmp_path, exp, v, tmp_path / "out" / "portada.jpg")
    assert origen == "fotograma"
    from PIL import Image
    assert Image.open(p).size == (1080, 1920) and Image.open(p).format == "JPEG"
    # Si el caso ya tiene portada, se usa esa.
    Image.new("RGB", (800, 800), (200, 10, 10)).save(tmp_path / "portada.png")
    p2, origen2 = portada.generar(tmp_path, exp, v, tmp_path / "out2" / "portada.jpg")
    assert origen2 == "existente" and Image.open(p2).size == (1080, 1920)
