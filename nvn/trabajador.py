"""Trabajador: toma etapas de la cola compartida y las ejecuta en este equipo.

Etapas: preparar → materiales → render → entrega → aviso.
Cada etapa se ejecuta con una reserva exclusiva (expediente + etapa) que se renueva
mientras se trabaja. Si la reserva se pierde (equipo suspendido, sin red, vencida),
el trabajo se cancela y nada de lo hecho por ese intento se entrega ni se avisa.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import threading
import time
from pathlib import Path

from . import aviso, editorial, media, portada, render, voz
from . import expediente as X
from .cola import Cola, ErrorCola
from .drive import Almacen, md5_archivo

log = logging.getLogger("nvn.trabajador")


class ReservaPerdida(Exception):
    pass


class Esperar(Exception):
    """La etapa no puede avanzar todavía (faltan materiales)."""

    def __init__(self, falta: list[str]):
        super().__init__(", ".join(falta))
        self.falta = falta


class Intervencion(Exception):
    """Error que requiere que tú lo revises (queda visible en el tablero)."""


class Reserva:
    """Renueva la reserva en segundo plano. `perdida` se activa si la cola la rechaza."""

    def __init__(self, cola: Cola, equipo: str, trabajo: dict, segundos: int, cada: int):
        self.cola, self.equipo, self.t = cola, equipo, trabajo
        self.segundos, self.cada = segundos, cada
        self.perdida = threading.Event()
        self._fin = threading.Event()
        self._hilo = threading.Thread(target=self._bucle, daemon=True)

    def __enter__(self):
        self._hilo.start()
        return self

    def __exit__(self, *a):
        self._fin.set()
        self._hilo.join(timeout=5)

    def _bucle(self):
        while not self._fin.wait(self.cada):
            try:
                r = self.cola.llamar("renovar", reintentos=1, equipo=self.equipo, id=self.t["id"],
                                     intento=self.t["intento"], segundos=self.segundos)
            except ErrorCola as e:
                log.warning("No se pudo renovar la reserva (%s); se reintenta", e)
                continue
            if self._fin.is_set():
                return  # el trabajo ya terminó: la reserva se cerró a propósito
            if not r.get("ok"):
                log.error("Reserva perdida para %s: %s", self.t["intento"], r.get("code"))
                self.perdida.set()
                return

    def detener(self):
        """Termina la renovación (se llama apenas el intento se cierra en la cola)."""
        self._fin.set()

    def verificar(self):
        if self.perdida.is_set():
            raise ReservaPerdida(self.t["intento"])
        # Comprobación síncrona antes de acciones con efectos externos (subir / avisar).
        r = self.cola.llamar("renovar", equipo=self.equipo, id=self.t["id"], intento=self.t["intento"],
                             segundos=self.segundos)
        if not r.get("ok"):
            self.perdida.set()
            raise ReservaPerdida(self.t["intento"])


class Trabajador:
    def __init__(self, cfg, cola: Cola, almacen: Almacen):
        self.cfg, self.cola, self.drive = cfg, cola, almacen
        self.equipo = cfg.equipo
        self.datos = cfg.datos_dir
        self.casos_dir = self.datos / "casos"
        self.casos_dir.mkdir(parents=True, exist_ok=True)
        c = cfg["cola"]
        self.seg_reserva, self.cada, self.espera = int(c["reserva_seg"]), int(c["renovar_seg"]), int(c["espera_seg"])
        self._reserva_actual: Reserva | None = None

    # ------------------------------------------------------------ bucle

    def senal(self, trabajo: str = "") -> bool:
        r = self.cola.llamar("senal", equipo=self.equipo, trabajo=trabajo)
        return bool(r.get("activo", True))

    def una_vez(self, etapas: list[str] | None = None, solo_id: str | None = None) -> dict | None:
        if not self.senal(""):
            log.info("Equipo %s en pausa: no toma trabajos nuevos", self.equipo)
            return None
        if solo_id:
            t = self.cola.llamar("tomar", equipo=self.equipo, id=solo_id, segundos=self.seg_reserva)
            if not t.get("ok"):
                log.info("%s: %s", solo_id, t.get("error"))
                return None
        else:
            r = self.cola.exigir("tomarSiguiente", equipo=self.equipo, etapas=etapas or [], segundos=self.seg_reserva)
            t = r.get("trabajo")
            if not t:
                return None
        return self.ejecutar(t)

    def bucle(self, etapas: list[str] | None = None):
        log.info("Trabajador %s iniciado (un trabajo a la vez). Ctrl+C para salir.", self.equipo)
        while True:
            try:
                hecho = self.una_vez(etapas)
            except ErrorCola as e:
                log.warning("Cola no disponible: %s", e)
                hecho = None
            if not hecho:
                time.sleep(self.espera)

    # ------------------------------------------------------------ ejecución

    def ejecutar(self, t: dict) -> dict:
        caso, etapa = t["caso"], t["etapa"]
        log.info("▶ %s · %s · intento %s", t["id"], etapa, t["intento"])
        self.cola.llamar("senal", equipo=self.equipo, trabajo=f"{t['id']} {etapa}")
        resultado = {"id": t["id"], "etapa": etapa, "intento": t["intento"]}
        with Reserva(self.cola, self.equipo, t, self.seg_reserva, self.cada) as res:
            self._reserva_actual = res
            try:
                salida = getattr(self, f"etapa_{etapa}")(t, caso, res)
                res.verificar()
                res.detener()
                r = self.cola.llamar("completar", equipo=self.equipo, id=t["id"], intento=t["intento"], resultado=salida)
                if not r.get("ok") and not self._ya_aplicado(t, salida):
                    raise ReservaPerdida(r.get("code", "") + " " + r.get("error", ""))
                resultado.update(ok=True, salida=salida)
                log.info("✔ %s · %s", t["id"], etapa)
            except Esperar as e:
                res.detener()
                self.cola.llamar("esperar", equipo=self.equipo, id=t["id"], intento=t["intento"], falta=", ".join(e.falta),
                                 segundos=max(60, self.espera * 3), carpeta=caso.get("DriveCarpeta") or "",
                                 titulo=t.get("_titulo", ""))
                resultado.update(ok=False, esperando=e.falta)
                log.info("… %s espera: %s", t["id"], ", ".join(e.falta))
            except ReservaPerdida as e:
                resultado.update(ok=False, invalidado=True)
                log.error("✖ %s · %s: intento invalidado (%s). No se entrega nada.", t["id"], etapa, e)
                self._descartar_entrega(t)
            except (Intervencion, media.ErrorMedia, render.ErrorRender, editorial.ErrorEditorial,
                    X.ErrorExpediente) as e:
                self._fallar(t, str(e), intervencion=True)
                resultado.update(ok=False, error=str(e))
            except (aviso.ErrorAviso, voz.ErrorVoz, ErrorCola, OSError, RuntimeError) as e:
                self._fallar(t, f"{type(e).__name__}: {e}", intervencion=False)
                resultado.update(ok=False, error=str(e))
            finally:
                try:
                    self.cola.llamar("senal", reintentos=1, equipo=self.equipo, trabajo="")
                except ErrorCola:
                    pass
        return resultado

    def _fallar(self, t, msg, intervencion):
        log.error("✖ %s · %s: %s", t["id"], t["etapa"], msg)
        if self._reserva_actual is not None:
            self._reserva_actual.detener()
        try:
            self.cola.llamar("fallar", equipo=self.equipo, id=t["id"], intento=t["intento"], error=msg[:900],
                             intervencion=intervencion)
        except ErrorCola as e:
            log.error("No se pudo registrar el error: %s", e)

    def _ya_aplicado(self, t, salida) -> bool:
        """Si la respuesta de 'completar' se perdió en la red, confirma si ya quedó aplicada."""
        try:
            c = self.cola.exigir("obtener", id=t["id"])["caso"]
        except ErrorCola:
            return False
        e = t["etapa"]
        if e == "entrega":
            return c.get("EntregaIntento") == t["intento"]
        if e == "render":
            return c.get("VideoArchivo") == salida.get("videoArchivo") and c.get("Etapa") == "entrega"
        return False

    def _descartar_entrega(self, t):
        if t["etapa"] != "entrega":
            return
        try:
            subs = self.drive.subcarpetas(self.drive.carpeta(f"casos/{t['id']}/entrega"))
            if t["intento"] in subs:
                self.drive.renombrar(subs[t["intento"]], f"_invalido_{t['intento']}")
        except Exception as e:  # no crítico
            log.warning("No se pudo marcar la carpeta del intento como inválida: %s", e)

    # ------------------------------------------------------------ utilidades de caso

    def dir_caso(self, id_: str) -> Path:
        d = self.casos_dir / id_
        d.mkdir(parents=True, exist_ok=True)
        return d

    def carpeta_drive(self, id_: str) -> str:
        return self.drive.carpeta(f"casos/{id_}")

    def bajar(self, id_: str) -> Path:
        d = self.dir_caso(id_)
        self.drive.sincronizar_bajada(self.carpeta_drive(id_), d)
        return d

    def subir(self, id_: str, res: Reserva | None = None):
        if res:
            res.verificar()
        self.drive.sincronizar_subida(self.dir_caso(id_), self.carpeta_drive(id_))

    # ------------------------------------------------------------ etapas

    def etapa_preparar(self, t, caso, res):
        d = self.bajar(t["id"])
        editorial.escribir_relato(d, caso)
        editorial.brief(d, caso, self.cfg["render"].get("reel_dir"))
        exp = X.cargar(d)
        cmd = self.cfg["editorial"].get("comando")
        if exp is None and cmd:
            log.info("Generando materiales editoriales con: %s", cmd)
            exp = editorial.ejecutar_herramienta(d, cmd, int(self.cfg["editorial"].get("timeout_seg", 900)))
            if res.perdida.is_set():
                raise ReservaPerdida(t["intento"])
        if exp is not None:
            exp, alertas = editorial.finalizar(d, caso, exp)
            if alertas:
                log.warning("Alertas de revisión %s: %s", t["id"], "; ".join(alertas))
        self.subir(t["id"], res)
        return self._materiales(t, caso, res, d, exp)

    def etapa_materiales(self, t, caso, res):
        d = self.bajar(t["id"])
        exp = X.cargar(d)
        if exp is not None and not (d / "guion_voz.txt").exists():
            exp, _ = editorial.finalizar(d, caso, exp)
            self.subir(t["id"], res)
        return self._materiales(t, caso, res, d, exp)

    def _materiales(self, t, caso, res, d, exp):
        carpeta = self.carpeta_drive(t["id"])
        t["_titulo"] = (exp or {}).get("titulo", "")
        caso["DriveCarpeta"] = carpeta
        if exp is not None and not X.video_existente(d, exp) and not X.audio_narracion(d, exp):
            if voz.disponible(self.cfg["elevenlabs"]) and not X.validar(exp):
                destino = d / ((exp.get("audio") or {}).get("archivo") or "audio/narracion.mp3")
                res.verificar()
                log.info("Generando narración con ElevenLabs (%d caracteres)", len(exp["guion_voz"]))
                voz.generar(self.cfg["elevenlabs"], exp["guion_voz"], destino)
                self.subir(t["id"], res)  # se guarda en Drive de inmediato: no se paga dos veces
        completo, falta = X.estado_materiales(d, exp)
        if not completo:
            raise Esperar(falta)
        a = X.audio_narracion(d, exp) if exp and not X.video_existente(d, exp) else None
        if a and voz.guion_cambio(a, exp.get("guion_voz", "")):
            log.warning("El guion cambió después de generar el audio; se usa el audio existente. "
                        "Borra audio/narracion.mp3 si quieres regenerarlo.")
        return {"completo": True, "carpeta": carpeta, "titulo": exp.get("titulo", "")}

    def etapa_render(self, t, caso, res):
        d = self.bajar(t["id"])
        exp = X.cargar(d)
        completo, falta = X.estado_materiales(d, exp)
        if not completo:
            raise Intervencion("Faltan materiales para renderizar: " + ", ".join(falta))
        rdir = d / "render"
        rdir.mkdir(exist_ok=True)
        huella = X.huella(d, exp)
        final, meta_p = rdir / "final.mp4", rdir / "final.json"
        cv = self.cfg["video"]
        meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
        if final.exists() and meta.get("huella") == huella and final.stat().st_size == meta.get("bytes"):
            log.info("Reutilizando MP4 final ya validado (%s bytes)", f"{final.stat().st_size:,}")
            info = media.validar(final, int(cv["max_bytes"]), decodificar=False)
            ajuste_nota, res_txt = meta.get("nota", ""), meta.get("resolucion", f"{info.ancho}x{info.alto}")
        else:
            crudo = rdir / "render_crudo.mp4"
            render.renderizar(d, exp, crudo, self.cfg["render"], cancelar=res.perdida)
            if res.perdida.is_set():
                raise ReservaPerdida(t["intento"])
            cr = self.cfg["render"]
            aj = media.ajustar_peso(crudo, final, cv, alto_base=int(cr["alto"]), ancho_base=int(cr["ancho"]))
            try:
                media.validar(final, int(cv["max_bytes"]), decodificar=bool(cv.get("validar_decodificacion", True)))
            except media.ErrorMedia:
                final.unlink(missing_ok=True)  # el MP4 queda fuera de la entrega
                raise
            ajuste_nota, res_txt = aj.nota, aj.resolucion
            meta = {"huella": huella, "bytes": aj.bytes, "resolucion": res_txt, "nota": aj.nota,
                    "md5": md5_archivo(final), "recodificado": aj.recodificado}
            meta_p.write_text(json.dumps(meta, indent=2), encoding="utf-8")
            crudo.unlink(missing_ok=True)
        res.verificar()
        carpeta = self.drive.carpeta(f"casos/{t['id']}/render/{t['intento']}")
        arch = self.drive.subir(final, carpeta, "video.mp4")
        if arch.bytes != final.stat().st_size:
            raise RuntimeError("El MP4 subido no coincide en tamaño")
        meta.update(drive_id=arch.id)
        meta_p.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        nota = f"Resolución final {res_txt}. {ajuste_nota}".strip() if ajuste_nota else ""
        return {"videoArchivo": arch.id, "videoBytes": arch.bytes, "resolucion": res_txt, "nota": nota}

    def _video_final(self, t, caso, d: Path) -> Path:
        final = d / "render" / "final.mp4"
        meta_p = d / "render" / "final.json"
        meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
        if final.exists() and meta.get("drive_id") == caso.get("VideoArchivo") and final.stat().st_size == int(caso.get("VideoBytes") or 0):
            return final
        info = self.drive.info(caso.get("VideoArchivo"))
        if not info:
            raise Intervencion("No se encuentra en Drive el MP4 validado; reintenta la etapa render")
        log.info("Bajando MP4 validado desde Drive (%s bytes)", f"{info.bytes:,}")
        self.drive.bajar(info.id, final)
        meta_p.write_text(json.dumps({"drive_id": info.id, "bytes": info.bytes}, indent=2), encoding="utf-8")
        return final

    def etapa_entrega(self, t, caso, res):
        d = self.bajar(t["id"])
        exp = X.cargar(d) or {}
        cv = self.cfg["video"]
        video = self._video_final(t, caso, d)
        media.validar(video, int(cv["max_bytes"]), decodificar=False)
        edir = d / "entrega" / t["intento"]
        edir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(video, edir / "video.mp4")
        _, origen = portada.generar(d, exp, video, edir / "portada.jpg", self.cfg["portada"].get("fuente") or "",
                                    self.cfg["portada"].get("segundo"))
        desc = (d / "descripcion.txt").read_text(encoding="utf-8") if (d / "descripcion.txt").exists() else X.texto_descripcion(exp)
        autores = [a.strip() for a in re.findall(r"autor:\s*([^,]+)", caso.get("Referencia", ""))]
        alertas = X.alertas_anonimato([desc], autores)
        if alertas:
            raise Intervencion("Anonimato en descripcion.txt: " + "; ".join(alertas))
        (edir / "descripcion.txt").write_text(desc, encoding="utf-8")
        log.info("Portada: %s", origen)
        res.verificar()
        carpeta = self.drive.carpeta(f"casos/{t['id']}/entrega/{t['intento']}")
        subidos = {}
        for n in X_ENTREGA:
            res.verificar()
            subidos[n] = self.drive.subir(edir / n, carpeta, n)
        remotos = {a.nombre: a for a in self.drive.listar(carpeta)}
        for n in X_ENTREGA:
            if n not in remotos or remotos[n].bytes != (edir / n).stat().st_size:
                raise RuntimeError(f"{n} no quedó completo en Drive")
        if remotos["video.mp4"].md5 and remotos["video.mp4"].md5 != md5_archivo(edir / "video.mp4"):
            raise RuntimeError("video.mp4 en Drive no coincide con el validado")
        if remotos["video.mp4"].bytes > int(cv["max_bytes"]):
            raise Intervencion("video.mp4 supera el máximo")
        shutil.rmtree(edir, ignore_errors=True)
        return {"carpeta": carpeta, "enlace": self.drive.enlace_carpeta(carpeta), "videoBytes": remotos["video.mp4"].bytes,
                "portada": origen}

    def etapa_aviso(self, t, caso, res):
        d = self.dir_caso(t["id"])
        desc_p = d / "descripcion.txt"
        if not desc_p.exists():
            self.bajar(t["id"])
        desc = desc_p.read_text(encoding="utf-8") if desc_p.exists() else ""
        titulo = caso.get("Titulo") or t["id"]
        extra = []
        if caso.get("Sensible") == "Sí":
            extra.append("Testimonio sensible: revisa antes de publicar")
        if (caso.get("Permiso") or "").lower() == "pendiente":
            extra.append("Permiso pendiente")
        if "720" in str(caso.get("Resolucion", "")):
            extra.append("Entregado en 720x1280 por límite de peso")
        texto = aviso.componer(titulo, caso.get("DriveEnlace", ""), desc, extra)
        res.verificar()
        canal = aviso.enviar(self.cfg["aviso"], titulo, texto, self.datos)
        return {"canal": canal}


X_ENTREGA = ("video.mp4", "portada.jpg", "descripcion.txt")
