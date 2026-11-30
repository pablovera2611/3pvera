"""Línea de comandos NVN. Ejecuta `nvn --help` (o `python -m nvn --help`)."""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import sys
from pathlib import Path

from . import config as C
from . import expediente as X
from . import historias, media, portada
from .cola import Cola, ErrorCola

log = logging.getLogger("nvn")


def _logging(cfg, verboso: bool):
    fmt = "%(asctime)s %(levelname)-7s %(message)s"
    handlers = [logging.StreamHandler(sys.stdout)]
    try:
        d = cfg.datos_dir / "registros"
        d.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(d / f"{cfg.equipo}.log", encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(level=logging.DEBUG if verboso else logging.INFO, format=fmt, datefmt="%H:%M:%S",
                        handlers=handlers, force=True)
    for ruidoso in ("googleapiclient", "urllib3", "google_auth_httplib2"):
        logging.getLogger(ruidoso).setLevel(logging.WARNING)


def _cola(cfg) -> Cola:
    return Cola(cfg["cola"]["url"], cfg["cola"]["token"])


def _drive(cfg, interactivo=False):
    from . import drive

    return drive.crear(cfg, interactivo=interactivo)


def _trabajador(cfg):
    from .trabajador import Trabajador

    return Trabajador(cfg, _cola(cfg), _drive(cfg))


def _imprimir(o):
    print(json.dumps(o, ensure_ascii=False, indent=2))


# ------------------------------------------------------------------ comandos

def cmd_verificar(cfg, a):
    ok = True

    def linea(estado, txt):
        nonlocal ok
        ok = ok and estado != "✖"
        print(f" {estado} {txt}")

    print(f"Equipo: {cfg.equipo} · config: {cfg.ruta or '(sin archivo)'} · datos: {cfg.datos_dir}")
    for b in ("ffmpeg", "ffprobe"):
        linea("✔" if shutil.which(b) else "✖", f"{b}: {shutil.which(b) or 'no encontrado'}")
    if shutil.which("ffmpeg"):
        v = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
        linea("✔" if "libx264" in v else "✖", "FFmpeg con libx264")
    try:
        r = _cola(cfg).llamar("listar", reintentos=1)
        linea("✔" if r.get("ok") else "✖", f"Cola: {'conectada' if r.get('ok') else r.get('error')}")
    except ErrorCola as e:
        linea("✖", f"Cola: {e}")
    try:
        _drive(cfg)
        linea("✔", f"Drive ({cfg['drive']['modo']})")
    except Exception as e:
        linea("✖", f"Drive: {e}")
    av = cfg["aviso"]
    listo = av["canal"] == "archivo" or (av["canal"] == "telegram" and av["telegram_token"] and av["telegram_chat_id"]) or \
        (av["canal"] == "email" and av["email_usuario"] and av["email_clave"])
    linea("✔" if listo else "✖", f"Aviso por {av['canal']}")
    from . import voz

    linea("✔" if voz.disponible(cfg["elevenlabs"]) else "·", "ElevenLabs " + ("configurado" if voz.disponible(cfg["elevenlabs"]) else "sin credenciales (se acepta audio manual)"))
    r = cfg["render"]
    if r["comando"]:
        linea("✔", f"Render: comando propio {r['comando']}")
    elif r["motor"] == "reel":
        _verificar_reel(r, linea)
    else:
        linea("·", "Render: interno de respaldo (sin subtítulos; configura render.motor = \"reel\" para usar tu kit REEL)")
    linea("✔" if cfg["editorial"]["comando"] else "·", "Editorial: " + (str(cfg["editorial"]["comando"]) or "") if cfg["editorial"]["comando"] else "Editorial: manual con brief_editorial.md")
    return 0 if ok else 1


def _verificar_reel(r: dict, linea) -> None:
    import os

    d = Path(os.path.expandvars(os.path.expanduser(r["reel_dir"] or "")))
    if not r["reel_dir"] or not (d / "reel.py").exists():
        linea("✖", f"Render REEL: no se encuentra reel.py en render.reel_dir ({r['reel_dir'] or 'vacío'})")
        return
    py = r["python"] or sys.executable
    t = subprocess.run([py, "-c", "import PIL, numpy, imageio_ffmpeg"], capture_output=True, text=True)
    linea("✔" if t.returncode == 0 else "✖",
          f"Render REEL (imágenes): {d} · Python {py}" + ("" if t.returncode == 0 else f" · faltan librerías: {t.stderr.strip()[-120:]}"))
    construir = d / "nvn-kit" / "patio4" / "director" / "construir.py"
    cli = os.environ.get("REEL_HF_CLI") or os.path.join(os.path.expanduser("~"), ".claude", "skills", "hyperframes", "scripts", "plugin-cli.mjs")
    ok_voxel = construir.exists() and os.path.exists(cli) and shutil.which("node")
    linea("✔" if ok_voxel else "·", "Render REEL (voxel/director): " + ("listo" if ok_voxel else
          "incompleto (necesita construir.py, Node y la skill hyperframes; solo si usas el estilo voxel con director)"))


def _poner_en_seccion(texto: str, seccion: str, pares: dict) -> str:
    """Pone/actualiza claves dentro de una sección de un TOML sin tocar el resto."""
    import re

    lineas = texto.splitlines()
    ini = next((i for i, l in enumerate(lineas) if l.strip() == f"[{seccion}]"), None)
    if ini is None:
        lineas += ["", f"[{seccion}]"]
        ini = len(lineas) - 1
    fin = next((i for i in range(ini + 1, len(lineas)) if lineas[i].strip().startswith("[")), len(lineas))
    for clave, valor in pares.items():
        linea = f"{clave} = {json.dumps(valor, ensure_ascii=False)}"
        idx = next((i for i in range(ini + 1, fin) if re.match(rf"\s*{clave}\s*=", lineas[i])), None)
        if idx is not None:
            lineas[idx] = linea
        else:
            lineas.insert(ini + 1, linea)
            fin += 1
    return "\n".join(lineas) + "\n"


def cmd_config_reel(cfg, a):
    import os

    carpeta = Path(os.path.expandvars(os.path.expanduser(a.carpeta.strip().strip('"'))))
    if not (carpeta / "reel.py").exists():
        print(f"No encuentro reel.py en {carpeta}.\n¿Terminó INSTALAR.bat? Revisa que la ruta sea la carpeta REEL (la que contiene reel.py).")
        return 1
    destino = cfg.ruta or (C.DIR_USUARIO / "config.toml")
    if not destino.exists():
        print(f"No existe {destino}. Ejecuta primero el instalador de nvn.")
        return 1
    texto = destino.read_text(encoding="utf-8-sig")
    nuevo = _poner_en_seccion(texto, "render", {"motor": "reel", "reel_dir": str(carpeta).replace("\\", "/")})
    destino.write_text(nuevo, encoding="utf-8")  # UTF-8 sin BOM
    print(f"Listo: {destino}\n  motor = reel\n  reel_dir = {str(carpeta).replace(chr(92), '/')}\nAhora ejecuta: nvn verificar")


def cmd_conectar_drive(cfg, a):
    d = _drive(cfg, interactivo=True)
    print(f"Drive conectado. Carpeta raíz: {d.enlace_carpeta(getattr(d, 'raiz_id', ''))}")


def cmd_importar(cfg, a):
    if a.texto or a.archivo == "-":
        texto = sys.stdin.read() if (a.archivo == "-" or not a.archivo) else Path(a.archivo).read_text(encoding="utf-8")
        hs = historias.desde_texto(texto, permiso=a.permiso if a.permiso is not None else "Pendiente")
    else:
        coms = historias.leer_comentarios(Path(a.archivo))
        hs = historias.agrupar_hilos(coms, Path(a.archivo).name, a.minimo)
        if a.permiso is not None:
            for h in hs:
                h.permiso = a.permiso
        print(f"{len(coms)} comentarios → {len(hs)} hilos con relato")
    for h in hs:
        historias.evaluar(h)
    r = _cola(cfg).exigir("importar", items=[h.a_item() for h in hs])
    print(f"Nuevas: {len(r['creados'])} · ya existían: {len(r['duplicados'])} · hilos actualizados: {len(r['actualizados'])}")
    if r["creados"]:
        print("IDs:", ", ".join(r["creados"]))


def cmd_proponer(cfg, a):
    casos = _cola(cfg).exigir("listar", estado="Candidata")["casos"]
    hs = []
    for c in casos:
        h = historias.Historia(clave=c["ID"], relato=c.get("Relato", ""), permiso=c.get("Permiso", ""))
        h.respuestas = [historias.Comentario(texto=t) for t in (c.get("Respuestas") or "").split("\n") if t.strip()]
        hs.append(h)
    sel = historias.seleccion_corta(hs, a.n)
    rep = historias.informe(sel).replace("## ", "## ", 1)
    for h in sel:
        rep = rep.replace(f"Puntaje {h.puntaje}", f"{h.clave} · Puntaje {h.puntaje}", 1)
    salida = cfg.datos_dir / "seleccion_corta.md"
    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_text(rep, encoding="utf-8")
    for h in sel:
        print(f"{h.clave}  {h.puntaje:5}  {h.evidencia:<32} {h.gancho[:90]}")
    print(f"\nInforme: {salida}\nAprueba desde el celular: Estado = Aprobada y elige Estilo.")


def _registrar_existente(cfg, a) -> str:
    """Registra un MP4 ya hecho en la cola y lo deja listo para el circuito de entrega."""
    video = Path(a.video.strip().strip('"'))
    if not video.exists():
        sys.exit(f"No existe {video}")
    desc = Path(a.descripcion_archivo.strip().strip('"')).read_text(encoding="utf-8-sig") if a.descripcion_archivo else (a.descripcion or "")
    cola = _cola(cfg)
    clave = "existente:" + video.name
    r = cola.exigir("importar", items=[{"clave": clave, "relato": a.relato or f"Caso existente: {video.name}",
                                        "titulo": a.titulo, "estilo": a.estilo, "referencia": str(video.name),
                                        "fuente": "Caso existente", "permiso": "No aplica"}])
    id_ = (r["creados"] or r["duplicados"] or r["actualizados"])[0]
    d = cfg.datos_dir / "casos" / id_
    d.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(video, d / "video_existente.mp4")
    if a.portada:
        portada.normalizar(Path(a.portada), d / "portada.jpg")
    exp = {"version": 1, "id": id_, "titulo": a.titulo, "estilo": X.estilo_clave(a.estilo),
           "video_existente": "video_existente.mp4", "portada": {"texto": a.texto_portada or a.titulo, "segundo": a.segundo},
           "publicacion": {"titulo": a.titulo, "descripcion": desc}}
    X.guardar(d, exp)
    (d / "descripcion.txt").write_text(X.texto_descripcion(exp), encoding="utf-8")
    dr = _drive(cfg)
    dr.sincronizar_subida(d, dr.carpeta(f"casos/{id_}"))
    cola.exigir("actualizar", id=id_, campos={"Estado": "Lista para render"})
    cola.exigir("reintentar", id=id_, etapa="render")
    return id_


def cmd_caso_existente(cfg, a):
    id_ = _registrar_existente(cfg, a)
    print(f"{id_} listo para el circuito render → validación/peso → portada → Drive → aviso.")
    print(f"Procésalo ahora con:  nvn trabajar --caso {id_}")


def cmd_entregar(cfg, a):
    """Un solo paso: toma un MP4 ya hecho, lo deja bajo 100 MB, hace la portada, lo sube a Drive y avisa."""
    id_ = _registrar_existente(cfg, a)
    print(f"{id_}: entregando (peso, portada, Drive, aviso)…")
    return cmd_trabajar(cfg, argparse.Namespace(caso=id_, una_vez=False, etapas=None))


def cmd_trabajar(cfg, a):
    t = _trabajador(cfg)
    if a.caso:
        hechos = 0
        while True:
            r = t.una_vez(solo_id=a.caso)
            if not r or not r.get("ok"):
                if r:
                    _imprimir(r)
                break
            hechos += 1
        c = t.cola.exigir("obtener", id=a.caso)["caso"]
        print(f"{a.caso}: {c['Estado']} · etapa pendiente: {c.get('Etapa') or '—'} · error: {c.get('Error') or '—'}")
        if c.get("DriveEnlace"):
            print("Drive:", c["DriveEnlace"])
        return 0 if not c.get("Error") else 1
    if a.una_vez:
        r = t.una_vez(a.etapas)
        _imprimir(r) if r else print("Sin trabajos disponibles.")
        return
    t.bucle(a.etapas)


def cmd_pausa(cfg, a, activo: bool):
    eq = a.equipo or cfg.equipo
    _cola(cfg).exigir("activarEquipo", equipo=eq, activo=activo)
    print(f"Equipo {eq}: {'ACTIVO (toma trabajos)' if activo else 'EN PAUSA (no toma trabajos nuevos)'}")


def cmd_estado(cfg, a):
    cola = _cola(cfg)
    if a.id:
        _imprimir(cola.exigir("obtener", id=a.id)["caso"])
        return
    r = cola.exigir("listar")
    for c in r["casos"]:
        if c["Estado"] in ("Publicada", "Descartada") and not a.todos:
            continue
        res = f" [{c['ReservaEquipo']} {c['ReservaEtapa']}]" if c.get("ReservaIntento") else ""
        err = f"  ⚠ {c['Error']}" if c.get("Error") else ""
        falta = f"  falta: {c['Falta']}" if c.get("Falta") else ""
        print(f"{c['ID']}  {c['Estado']:<20} {c.get('Etapa') or '':<10} {str(c.get('Titulo') or c.get('Gancho') or '')[:40]:<40}{res}{falta}{err}")
    print("\nEquipos:")
    for w in r.get("equipos", []):
        print(f"  {w['Equipo']:<16} {'activo' if w.get('Activo') not in (False, 'FALSE', 'false') else 'pausado'}  última señal {w.get('UltimaSenal')}  {w.get('TrabajoActual') or ''}")


def cmd_aprobar(cfg, a):
    campos = {"Estado": "Aprobada"}
    if a.estilo:
        campos["Estilo"] = a.estilo
    _cola(cfg).exigir("actualizar", id=a.id, campos=campos)
    print(f"{a.id} aprobada.")


def cmd_publicada(cfg, a):
    _cola(cfg).exigir("actualizar", id=a.id, campos={"Estado": "Publicada"})
    print(f"{a.id} marcada como publicada.")


def cmd_reintentar(cfg, a):
    _cola(cfg).exigir("reintentar", id=a.id, etapa=a.etapa)
    print(f"{a.id}: error limpiado{', etapa ' + a.etapa if a.etapa else ''}. Lo tomará el próximo equipo activo.")


def cmd_abrir(cfg, a):
    from .trabajador import Trabajador

    t = Trabajador(cfg, _cola(cfg), _drive(cfg))
    d = t.bajar(a.id)
    print(d)


def _caso_local(cfg, id_):
    dr = _drive(cfg)
    d = cfg.datos_dir / "casos" / id_
    d.mkdir(parents=True, exist_ok=True)
    carpeta = dr.carpeta(f"casos/{id_}")
    dr.sincronizar_bajada(carpeta, d)
    return dr, carpeta, d


def cmd_expediente(cfg, a):
    """Recibe lo que escribió Claude (expediente.json, o la respuesta pegada en un .txt)."""
    from . import editorial

    dr, carpeta, d = _caso_local(cfg, a.id)
    previo = (d / X.NOMBRE).read_bytes() if (d / X.NOMBRE).exists() else None
    if a.archivo:
        src = Path(a.archivo.strip().strip('"'))
        if not src.exists():
            print(f"No existe {src}")
            return 1
        try:
            exp = editorial._extraer_json(src.read_text(encoding="utf-8-sig"))
        except editorial.ErrorEditorial as e:
            print(f"No pude leer el JSON de {src.name}: {e}")
            return 1
        X.guardar(d, exp)
    if X.cargar(d) is None:
        print(f"Falta el expediente. Pega la respuesta de Claude en un archivo y ejecuta:\n  nvn expediente {a.id} \"C:\\ruta\\respuesta.txt\"")
        return 1
    caso = _cola(cfg).exigir("obtener", id=a.id)["caso"]
    try:
        exp, alertas = editorial.finalizar(d, caso, X.cargar(d))
    except (editorial.ErrorEditorial, X.ErrorExpediente) as e:
        # Un expediente rechazado no debe quedar como el del caso.
        if previo is None:
            (d / X.NOMBRE).unlink(missing_ok=True)
        else:
            (d / X.NOMBRE).write_bytes(previo)
        print(f"El expediente tiene problemas: {e}\nPídele a Claude que lo corrija y vuelve a ejecutar este comando.")
        return 1
    dr.sincronizar_subida(d, carpeta)
    print(f"Expediente de {a.id} listo: {len(exp['escenas'])} escenas, estilo {X.ESTILOS_INV[exp['estilo']]}.\n"
          f"Archivos en {d}:\n"
          f"  guion_voz.txt   → pégalo en ElevenLabs y descarga el audio\n"
          f"  prompts.md      → prompts de las imágenes para Gemini (una por escena: e01, e02…)\n"
          f"  descripcion.txt → título y descripción para publicar")
    for al in alertas:
        print(f"  ⚠ {al}")
    print(f"\nCuando tengas el audio y el zip de imágenes:\n  nvn materiales {a.id} --audio \"C:\\ruta\\voz.mp3\" --imagenes \"C:\\ruta\\imagenes.zip\"")


def _traer_imagenes(origen: Path, destino: Path) -> list[Path]:
    import zipfile

    destino.mkdir(parents=True, exist_ok=True)
    out = []
    if origen.is_dir():
        for p in sorted(origen.iterdir()):
            if p.suffix.lower() in X.EXT_IMAGEN:
                shutil.copyfile(p, destino / p.name)
                out.append(destino / p.name)
        return out
    with zipfile.ZipFile(origen) as z:
        for info in z.infolist():
            nombre = Path(info.filename).name
            if (info.is_dir() or "__MACOSX" in info.filename or nombre.startswith(".")
                    or Path(nombre).suffix.lower() not in X.EXT_IMAGEN):
                continue
            with z.open(info) as fi, open(destino / nombre, "wb") as fo:
                shutil.copyfileobj(fi, fo)
            out.append(destino / nombre)
    return out


def cmd_materiales(cfg, a):
    """Incorpora el audio (mp3 de ElevenLabs) y las imágenes (zip de Gemini) de un caso."""
    import tempfile

    dr, carpeta, d = _caso_local(cfg, a.id)
    exp = X.cargar(d)
    if exp is None:
        print(f"Primero hay que cargar el expediente:\n  nvn expediente {a.id} \"C:\\ruta\\respuesta.txt\"")
        return 1
    borrar_en_drive = []  # (subcarpeta, nombre) de versiones anteriores que ya no valen
    if a.audio:
        src = Path(a.audio.strip().strip('"'))
        if not src.exists():
            print(f"No existe el audio {src}")
            return 1
        (d / "audio").mkdir(exist_ok=True)
        destino = d / "audio" / f"narracion{src.suffix.lower()}"
        for viejo in (d / "audio").glob("narracion.*"):
            if viejo.name != destino.name:
                borrar_en_drive.append(("audio", viejo.name))
            viejo.unlink()
        shutil.copyfile(src, destino)
        exp.setdefault("audio", {}).update(archivo=f"audio/{destino.name}", fuente="manual")
        print(f"Audio: {src.name} → audio/{destino.name}")
    if a.fondo:
        src = Path(a.fondo.strip().strip('"'))
        if not src.exists():
            print(f"No existe el fondo {src}")
            return 1
        (d / "imagenes").mkdir(exist_ok=True)
        nuevo_fondo = d / "imagenes" / f"fondo_voxel{src.suffix.lower()}"
        for viejo in (d / "imagenes").glob("fondo_voxel.*"):
            if viejo.name != nuevo_fondo.name:
                borrar_en_drive.append(("imagenes", viejo.name))
            viejo.unlink()
        shutil.copyfile(src, nuevo_fondo)
        print("Fondo voxel incorporado")
    if a.imagenes:
        origen = Path(a.imagenes.strip().strip('"'))
        if not origen.exists():
            print(f"No existe {origen}")
            return 1
        with tempfile.TemporaryDirectory(prefix="nvn_img_") as tmp:
            tmp = Path(tmp)
            traidas = _traer_imagenes(origen, tmp / "imagenes")
            asignadas = {}
            for i, esc in enumerate(exp["escenas"]):
                img = X.imagen_escena(tmp, {"id": esc["id"]}, i)
                if img:
                    asignadas[esc["id"]] = (i, img)
            sobran = [p.name for p in traidas if p not in {v[1] for v in asignadas.values()}]
            if not asignadas:
                print(f"No pude asignar ninguna imagen a las escenas ({len(traidas)} archivos de imagen).\n"
                      f"Nómbralas con el número de la escena: 01.png, 02.png… (o e01, plano01…) y repite.")
                return 1
            (d / "imagenes").mkdir(exist_ok=True)
            for sid, (i, img) in asignadas.items():
                esc = exp["escenas"][i]
                viejo = X.imagen_escena(d, esc, i)
                canon = d / "imagenes" / f"{sid}{img.suffix.lower()}"
                if viejo and viejo != canon:
                    viejo.unlink()  # reemplaza la anterior aunque tenga otra extensión
                    borrar_en_drive.append(("imagenes", viejo.name))
                shutil.copyfile(img, canon)
            print(f"Imágenes: {len(asignadas)} de {len(exp['escenas'])} escenas asignadas")
            if sobran:
                print("  Sin asignar (no se usaron): " + ", ".join(sobran[:8]))
    X.guardar(d, exp)
    dr.sincronizar_subida(d, carpeta)
    for sub, nombre in borrar_en_drive:
        cid = dr.carpeta(f"casos/{a.id}/{sub}")
        for f in dr.listar(cid):
            if f.nombre == nombre:
                dr.eliminar(f.id)
    completo, falta = X.estado_materiales(d, exp)
    if completo:
        # Que el trabajador lo tome sin esperar el intervalo de revisión.
        _cola(cfg).llamar("reintentar", id=a.id)
        print(f"\nMateriales completos ✔. El trabajador lo toma solo (nvn trabajar), o ahora mismo:\n  nvn trabajar --caso {a.id}")
        return 0
    print("\nTodavía falta: " + ", ".join(falta))
    return 0


def cmd_subir(cfg, a):
    d = cfg.datos_dir / "casos" / a.id
    if not d.exists():
        sys.exit(f"No existe {d}. Usa primero: nvn abrir {a.id}")
    exp = X.cargar(d)
    if exp:
        p = X.validar(exp)
        if p:
            print("⚠ expediente.json con problemas:\n - " + "\n - ".join(p))
    dr = _drive(cfg)
    s = dr.sincronizar_subida(d, dr.carpeta(f"casos/{a.id}"))
    print(f"Subidos {len(s)} archivos.")
    if exp:
        ok, falta = X.estado_materiales(d, exp)
        print("Materiales completos." if ok else "Falta: " + ", ".join(falta))


def cmd_ajustar(cfg, a):
    cr = cfg["render"]
    r = media.ajustar_peso(a.entrada, a.salida, cfg["video"], alto_base=int(cr["alto"]), ancho_base=int(cr["ancho"]))
    i = media.validar(r.ruta, int(cfg["video"]["max_bytes"]), decodificar=bool(cfg["video"]["validar_decodificacion"]))
    print(f"{r.ruta}: {r.bytes:,} bytes · {r.resolucion} · {i.fps} fps · {'recodificado' if r.recodificado else 'sin recodificar'} {r.nota}".replace(",", "."))


def cmd_portada(cfg, a):
    exp = {"titulo": a.titulo, "portada": {"texto": a.titulo}}
    p, o = portada.generar(Path(a.caso or "."), exp, Path(a.video) if a.video else None, Path(a.salida),
                           cfg["portada"].get("fuente") or "", a.segundo)
    print(f"{p} ({o})")


def cmd_validar(cfg, a):
    d = Path(a.carpeta)
    exp = X.cargar(d)
    if exp is None:
        sys.exit("No hay expediente.json")
    p = X.validar(exp)
    print("Expediente válido." if not p else "Problemas:\n - " + "\n - ".join(p))
    ok, falta = X.estado_materiales(d, exp)
    print("Materiales completos." if ok else "Falta: " + ", ".join(falta))
    return 0 if not p else 1


def cmd_cola_local(cfg, a):
    raiz = C.RAIZ_PROYECTO
    estado = Path(a.estado or cfg.datos_dir / "cola_local.json")
    drive_dir = Path(a.drive or cfg["drive"].get("local_dir") or cfg.datos_dir / "drive_local")
    args = ["node", str(raiz / "tools" / "servidor_cola_local.js"), "--puerto", str(a.puerto), "--estado", str(estado),
            "--drive", str(drive_dir), "--token", cfg["cola"]["token"] or "local"]
    print("Iniciando:", " ".join(args))
    return subprocess.call(args)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nvn", description="Flujo de producción Nadie Vio Nada")
    ap.add_argument("--config", help="ruta a config.toml (por defecto ~/.nvn/config.toml)")
    ap.add_argument("-v", "--verboso", action="store_true")
    sp = ap.add_subparsers(dest="cmd", required=True)

    sp.add_parser("verificar", help="revisa FFmpeg, cola, Drive y avisos")
    sp.add_parser("conectar-drive", help="autoriza Google Drive en este equipo (abre el navegador)")

    p = sp.add_parser("importar", help="importa Excel/CSV de Chat Z o relatos pegados")
    p.add_argument("archivo", nargs="?", help="archivo .xlsx/.csv o .txt (- = pegar por la entrada estándar)")
    p.add_argument("--texto", action="store_true", help="el archivo es texto pegado (relatos separados por ---)")
    p.add_argument("--minimo", type=int, default=140, help="mínimo de caracteres para considerar un relato")
    p.add_argument("--permiso", default=None, help="Pendiente | Concedido | No aplica")

    p = sp.add_parser("proponer", help="selección corta de candidatas")
    p.add_argument("-n", type=int, default=5)

    for nombre, ayuda in (("caso-existente", "conecta un MP4 ya hecho al circuito de entrega"),
                          ("entregar", "entrega un MP4 ya hecho en un solo paso: <100 MB, portada, Drive y aviso")):
        p = sp.add_parser(nombre, help=ayuda)
        p.add_argument("--video", required=True)
        p.add_argument("--titulo", required=True)
        p.add_argument("--descripcion")
        p.add_argument("--descripcion-archivo", help="archivo de texto con la descripción (recomendado para textos largos)")
        p.add_argument("--portada", help="imagen de portada existente (si no, se genera)")
        p.add_argument("--texto-portada")
        p.add_argument("--segundo", type=float, default=None, help="segundo del video para la portada")
        p.add_argument("--estilo", default="Imágenes", choices=list(X.ESTILOS))
        p.add_argument("--relato")

    p = sp.add_parser("trabajar", help="toma y ejecuta trabajos de la cola")
    p.add_argument("--una-vez", action="store_true")
    p.add_argument("--caso", help="procesa solo este expediente hasta donde se pueda")
    p.add_argument("--etapas", nargs="*", choices=["preparar", "materiales", "render", "entrega", "aviso"])

    for n, h in (("pausar", "este equipo deja de tomar trabajos nuevos"), ("activar", "este equipo vuelve a tomar trabajos")):
        p = sp.add_parser(n, help=h)
        p.add_argument("--equipo")

    p = sp.add_parser("estado", help="tablero resumido o detalle de un expediente")
    p.add_argument("id", nargs="?")
    p.add_argument("--todos", action="store_true")

    p = sp.add_parser("aprobar")
    p.add_argument("id")
    p.add_argument("--estilo", choices=list(X.ESTILOS))
    p = sp.add_parser("publicada")
    p.add_argument("id")
    p = sp.add_parser("reintentar", help="limpia el error y reintenta (opcional: una etapa concreta)")
    p.add_argument("id")
    p.add_argument("--etapa", choices=["preparar", "materiales", "render", "entrega", "aviso"])

    p = sp.add_parser("abrir", help="baja la carpeta del caso desde Drive a este equipo")
    p.add_argument("id")
    p = sp.add_parser("expediente", help="recibe el expediente.json que escribió Claude y prepara guion de voz y prompts")
    p.add_argument("id")
    p.add_argument("archivo", nargs="?", help="expediente.json, o un .txt con la respuesta de Claude pegada")
    p = sp.add_parser("materiales", help="incorpora el audio (ElevenLabs) y el zip de imágenes (Gemini) de un caso")
    p.add_argument("id")
    p.add_argument("--audio")
    p.add_argument("--imagenes", help="zip o carpeta con las imágenes")
    p.add_argument("--fondo", help="imagen de fondo voxel (estilo imágenes + voxel de fondo)")
    p = sp.add_parser("subir", help="sube a Drive lo que agregaste en la carpeta local del caso")
    p.add_argument("id")

    p = sp.add_parser("ajustar-video", help="deja un MP4 bajo el máximo de bytes (H.264/AAC)")
    p.add_argument("entrada")
    p.add_argument("salida")
    p = sp.add_parser("portada", help="genera una portada NVN")
    p.add_argument("--video")
    p.add_argument("--caso")
    p.add_argument("--titulo", required=True)
    p.add_argument("--segundo", type=float)
    p.add_argument("--salida", default="portada.jpg")
    p = sp.add_parser("validar", help="valida expediente.json y materiales de una carpeta de caso")
    p.add_argument("carpeta")

    p = sp.add_parser("config-reel", help="conecta el render con tu carpeta REEL (escribe config.toml por ti)")
    p.add_argument("carpeta", help="carpeta REEL (la que contiene reel.py)")

    p = sp.add_parser("cola-local", help="inicia el simulador local de la cola (pruebas / sin conexión)")
    p.add_argument("--puerto", type=int, default=8765)
    p.add_argument("--estado")
    p.add_argument("--drive")

    a = ap.parse_args(argv)
    try:
        cfg = C.cargar(a.config)
    except C.ErrorConfig as e:
        print(f"Error de configuración: {e}", file=sys.stderr)
        return 2
    _logging(cfg, a.verboso)
    tabla = {
        "verificar": cmd_verificar, "conectar-drive": cmd_conectar_drive, "importar": cmd_importar,
        "proponer": cmd_proponer, "caso-existente": cmd_caso_existente, "entregar": cmd_entregar, "trabajar": cmd_trabajar,
        "pausar": lambda c, x: cmd_pausa(c, x, False), "activar": lambda c, x: cmd_pausa(c, x, True),
        "estado": cmd_estado, "aprobar": cmd_aprobar, "publicada": cmd_publicada, "reintentar": cmd_reintentar,
        "abrir": cmd_abrir, "subir": cmd_subir, "expediente": cmd_expediente, "materiales": cmd_materiales, "ajustar-video": cmd_ajustar, "portada": cmd_portada,
        "validar": cmd_validar, "cola-local": cmd_cola_local, "config-reel": cmd_config_reel,
    }
    try:
        return tabla[a.cmd](cfg, a) or 0
    except ErrorCola as e:
        print(f"Error de cola: {e}", file=sys.stderr)
        return 2
    except media.ErrorMedia as e:
        print(f"Error de video: {e}", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
