"""Ingreso de lo que se produce a mano: respuesta de Claude, audio de ElevenLabs, zip de Gemini."""
import json
import subprocess
import zipfile

from PIL import Image

from conftest import hacer_config
from nvn import expediente as X
from nvn.cli import main as nvn
from nvn.cola import Cola


def _exp(estilo="imagenes"):
    return {"version": 1, "id": "x", "titulo": "La fogata", "estilo": estilo, "gancho": "¿Te detendrías?",
            "guion_voz": "Uno. Dos. Tres. Cuatro. Nadie vio nada.", "remate": "Nadie vio nada.",
            "prompt_maestro": "Noche fría en la ruta",
            "escenas": [{"id": f"e{i + 1:02d}", "narracion": f"Frase {i + 1}.", "prompt_visual": f"Escena {i + 1}"} for i in range(4)],
            "portada": {"texto": "¿Con quién habló?"},
            "publicacion": {"titulo": "La fogata", "descripcion": "Un relato de la comunidad.", "hashtags": ["nadievionada"]}}


def _zip(ruta, nombres, extra=True):
    with zipfile.ZipFile(ruta, "w") as z:
        for n in nombres:
            img = tmp_img(ruta.parent / "_t.png")
            z.write(img, f"imagenes/{n}")
        if extra:
            z.writestr("__MACOSX/._plano01.jpg", b"basura")
            z.writestr("LEEME.txt", "no es imagen")


def tmp_img(p):
    Image.new("RGB", (768, 1376), (30, 30, 90)).save(p)
    return p


def _mp3(p):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=3",
                    "-c:a", "libmp3lame", str(p)], check=True)
    return p


def test_flujo_manual_expediente_audio_y_zip(tmp_path, cola_local, capsys):
    cfgp = str(hacer_config(tmp_path, "pc-casa", cola_local))
    cola = Cola(cola_local["url"], "secreto")
    cola.exigir("importar", items=[{"clave": "k", "relato": "Un relato", "estilo": "Imágenes", "estado": "Aprobada"}])
    caso = cola_local["drive"] / "casos" / "NVN-0001"

    # 1) Claude responde en el chat; se pega la respuesta completa en un .txt
    respuesta = tmp_path / "respuesta.txt"
    respuesta.write_text("Aquí tienes el expediente:\n```json\n" + json.dumps(_exp(), ensure_ascii=False) + "\n```\nSuerte.", encoding="utf-8")
    assert nvn(["--config", cfgp, "expediente", "NVN-0001", str(respuesta)]) == 0
    for n in ("expediente.json", "guion_voz.txt", "prompts.md", "descripcion.txt"):
        assert (caso / n).exists(), n
    assert json.loads((caso / "expediente.json").read_text(encoding="utf-8"))["id"] == "NVN-0001"
    assert "e01" in (caso / "prompts.md").read_text(encoding="utf-8")

    # 2) audio de ElevenLabs + zip de Gemini con nombres planoNN y basura dentro
    zp = tmp_path / "gemini.zip"
    _zip(zp, ["plano01.jpg", "plano02.jpg", "plano03.jpg", "plano04.jpg"])
    mp3 = _mp3(tmp_path / "voz descargada.mp3")
    assert nvn(["--config", cfgp, "materiales", "NVN-0001", "--audio", str(mp3), "--imagenes", str(zp)]) == 0
    exp = X.cargar(caso)
    assert X.estado_materiales(caso, exp) == (True, [])
    assert sorted(p.name for p in (caso / "imagenes").iterdir()) == ["e01.jpg", "e02.jpg", "e03.jpg", "e04.jpg"]
    assert exp["audio"] == {"archivo": "audio/narracion.mp3", "fuente": "manual"}

    # 3) regenerar dos imágenes en otro formato: reemplazan a las anteriores
    zp2 = tmp_path / "regeneradas.zip"
    _zip(zp2, ["01.png", "02.png"], extra=False)
    assert nvn(["--config", cfgp, "materiales", "NVN-0001", "--imagenes", str(zp2)]) == 0
    nombres = sorted(p.name for p in (caso / "imagenes").iterdir())
    assert nombres == ["e01.png", "e02.png", "e03.jpg", "e04.jpg"]
    assert X.imagen_escena(caso, exp["escenas"][0], 0).name == "e01.png"

    # 4) nombres sin número: no adivina, no cambia nada
    zp3 = tmp_path / "raros.zip"
    _zip(zp3, ["Gemini_Generated_Image_ab12.png", "Gemini_Generated_Image_cd34.png"], extra=False)
    assert nvn(["--config", cfgp, "materiales", "NVN-0001", "--imagenes", str(zp3)]) == 1
    assert sorted(p.name for p in (caso / "imagenes").iterdir()) == nombres


def test_expediente_invalido_o_ilegible_no_se_sube(tmp_path, cola_local):
    cfgp = str(hacer_config(tmp_path, "pc-casa", cola_local))
    Cola(cola_local["url"], "secreto").exigir("importar", items=[{"clave": "k", "relato": "r", "estilo": "Imágenes", "estado": "Aprobada"}])
    malo = tmp_path / "malo.txt"
    malo.write_text("esto no es json", encoding="utf-8")
    assert nvn(["--config", cfgp, "expediente", "NVN-0001", str(malo)]) == 1
    incompleto = tmp_path / "inc.json"
    incompleto.write_text(json.dumps({"titulo": "x", "escenas": []}), encoding="utf-8")
    assert nvn(["--config", cfgp, "expediente", "NVN-0001", str(incompleto)]) == 1
    assert not (cola_local["drive"] / "casos" / "NVN-0001" / "prompts.md").exists()
    # materiales sin expediente
    assert nvn(["--config", cfgp, "materiales", "NVN-0001", "--audio", str(_mp3(tmp_path / "a.mp3"))]) == 1


def test_nombres_de_imagen_habituales(tmp_path):
    d = tmp_path / "caso"
    (d / "imagenes").mkdir(parents=True)
    esc = [{"id": f"e{i:02d}"} for i in range(1, 5)]
    for n in ("plano01.jpg", "fogata_p02.jpg", "imagen (3).png", "04_ruta.png"):
        Image.new("RGB", (8, 8)).save(d / "imagenes" / n)
    got = [X.imagen_escena(d, e, i).name for i, e in enumerate(esc)]
    assert got == ["plano01.jpg", "fogata_p02.jpg", "imagen (3).png", "04_ruta.png"]
