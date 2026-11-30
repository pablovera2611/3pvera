"""Almacenamiento en Google Drive (o carpeta local para pruebas).

Estructura en Drive (carpeta privada, solo tu cuenta):
    NVN Producción/
      casos/NVN-0007/            ← insumos compartidos entre equipos (rutas relativas)
        expediente.json, audio/, imagenes/, ...
        render/<intento>/video.mp4       ← MP4 final validado (punto de control)
        entrega/<intento>/video.mp4 · portada.jpg · descripcion.txt
"""
from __future__ import annotations

import hashlib
import logging
import mimetypes
import shutil
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

log = logging.getLogger("nvn.drive")

FOLDER = "application/vnd.google-apps.folder"
# Alcance "drive" (no "drive.file") para ver también lo que subes a mano desde el
# celular o el navegador (imágenes de Gemini, audio manual) en la carpeta del caso.
SCOPES = ["https://www.googleapis.com/auth/drive"]
NO_SINCRONIZAR = {"render", "entrega", ".tmp"}


@dataclass
class Archivo:
    id: str
    nombre: str
    bytes: int
    md5: str = ""


def md5_archivo(p: Path) -> str:
    h = hashlib.md5()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


class Almacen:
    """Interfaz común."""

    def carpeta(self, ruta: str) -> str: ...
    def listar(self, carpeta_id: str) -> list[Archivo]: ...
    def subcarpetas(self, carpeta_id: str) -> dict[str, str]: ...
    def subir(self, local: Path, carpeta_id: str, nombre: str | None = None) -> Archivo: ...
    def bajar(self, archivo_id: str, local: Path) -> Path: ...
    def info(self, archivo_id: str) -> Archivo | None: ...
    def renombrar(self, item_id: str, nombre: str) -> None: ...
    def eliminar(self, archivo_id: str) -> None: ...
    def enlace_carpeta(self, carpeta_id: str) -> str: ...

    # ---- sincronización de la carpeta de un caso (insumos) ----
    def sincronizar_bajada(self, carpeta_id: str, local: Path) -> list[str]:
        """Baja lo que falta o cambió. No borra archivos locales."""
        bajados = []
        local.mkdir(parents=True, exist_ok=True)
        for a in self.listar(carpeta_id):
            dst = local / a.nombre
            if not dst.exists() or dst.stat().st_size != a.bytes or (a.md5 and md5_archivo(dst) != a.md5):
                self.bajar(a.id, dst)
                bajados.append(str(dst))
        for nombre, sub in self.subcarpetas(carpeta_id).items():
            if nombre not in NO_SINCRONIZAR:
                bajados += self.sincronizar_bajada(sub, local / nombre)
        return bajados

    def sincronizar_subida(self, local: Path, carpeta_id: str) -> list[str]:
        """Sube lo nuevo o cambiado (compara md5)."""
        subidos = []
        remotos = {a.nombre: a for a in self.listar(carpeta_id)}
        subs = self.subcarpetas(carpeta_id)
        for p in sorted(local.iterdir()):
            if p.name.startswith(".") or p.name in NO_SINCRONIZAR or p.name.endswith(".tmp"):
                continue
            if p.is_dir():
                sid = subs.get(p.name) or self._crear_sub(carpeta_id, p.name)
                subidos += self.sincronizar_subida(p, sid)
            else:
                r = remotos.get(p.name)
                if r and r.bytes == p.stat().st_size and (not r.md5 or r.md5 == md5_archivo(p)):
                    continue
                self.subir(p, carpeta_id, p.name)
                subidos.append(str(p))
        return subidos

    def _crear_sub(self, padre: str, nombre: str) -> str: ...


class AlmacenLocal(Almacen):
    """Simula Drive con una carpeta. IDs = rutas relativas con '/'."""

    def __init__(self, raiz: Path):
        self.raiz = Path(raiz)
        self.raiz.mkdir(parents=True, exist_ok=True)

    def _p(self, i: str) -> Path:
        p = (self.raiz / i).resolve()
        if self.raiz.resolve() not in (p, *p.parents):
            raise ValueError("ruta fuera del almacén")
        return p

    def _id(self, p: Path) -> str:
        return p.resolve().relative_to(self.raiz.resolve()).as_posix()

    def carpeta(self, ruta: str) -> str:
        p = self._p(str(PurePosixPath(ruta)))
        p.mkdir(parents=True, exist_ok=True)
        return self._id(p)

    def _crear_sub(self, padre: str, nombre: str) -> str:
        return self.carpeta(f"{padre}/{nombre}")

    def listar(self, carpeta_id):
        d = self._p(carpeta_id)
        if not d.exists():
            return []
        return [Archivo(self._id(p), p.name, p.stat().st_size, md5_archivo(p)) for p in sorted(d.iterdir()) if p.is_file()]

    def subcarpetas(self, carpeta_id):
        d = self._p(carpeta_id)
        return {p.name: self._id(p) for p in sorted(d.iterdir()) if p.is_dir()} if d.exists() else {}

    def subir(self, local, carpeta_id, nombre=None):
        dst = self._p(carpeta_id) / (nombre or Path(local).name)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".subiendo")
        shutil.copyfile(local, tmp)
        tmp.replace(dst)
        return Archivo(self._id(dst), dst.name, dst.stat().st_size, md5_archivo(dst))

    def bajar(self, archivo_id, local):
        local = Path(local)
        local.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self._p(archivo_id), local)
        return local

    def info(self, archivo_id):
        p = self._p(archivo_id)
        return Archivo(archivo_id, p.name, p.stat().st_size, md5_archivo(p)) if p.is_file() else None

    def renombrar(self, item_id, nombre):
        p = self._p(item_id)
        if p.exists():
            p.rename(p.with_name(nombre))

    def eliminar(self, archivo_id):
        p = self._p(archivo_id)
        if p.is_file():
            p.unlink()

    def enlace_carpeta(self, carpeta_id):
        return self._p(carpeta_id).as_uri()


class AlmacenGoogle(Almacen):
    """Google Drive vía API (OAuth de aplicación de escritorio)."""

    def __init__(self, cliente_oauth: Path, token: Path, raiz_nombre: str, raiz_id: str = "", interactivo: bool = False):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds = None
        if Path(token).exists():
            creds = Credentials.from_authorized_user_file(str(token), SCOPES)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            Path(token).write_text(creds.to_json(), encoding="utf-8")
        if not creds or not creds.valid:
            if not interactivo:
                raise RuntimeError("Drive no está conectado en este equipo. Ejecuta: nvn conectar-drive")
            from google_auth_oauthlib.flow import InstalledAppFlow

            if not Path(cliente_oauth).exists():
                raise RuntimeError(f"Falta el archivo de cliente OAuth: {cliente_oauth} (ver docs/CONECTAR_CUENTAS.md)")
            flow = InstalledAppFlow.from_client_secrets_file(str(cliente_oauth), SCOPES)
            creds = flow.run_local_server(port=0)
            Path(token).parent.mkdir(parents=True, exist_ok=True)
            Path(token).write_text(creds.to_json(), encoding="utf-8")
        self.svc = build("drive", "v3", credentials=creds, cache_discovery=False)
        self._cache: dict[str, str] = {}
        self.raiz_id = raiz_id or self._buscar_o_crear("root", raiz_nombre)

    def _q(self, q: str, campos="files(id,name,size,md5Checksum,mimeType)"):
        res, token = [], None
        while True:
            r = self.svc.files().list(q=q, fields=f"nextPageToken,{campos}", pageSize=200, pageToken=token,
                                      spaces="drive").execute()
            res += r.get("files", [])
            token = r.get("nextPageToken")
            if not token:
                return res

    def _buscar_o_crear(self, padre: str, nombre: str) -> str:
        clave = f"{padre}/{nombre}"
        if clave in self._cache:
            return self._cache[clave]
        nom = nombre.replace("\\", "\\\\").replace("'", "\\'")
        r = self._q(f"'{padre}' in parents and name = '{nom}' and mimeType = '{FOLDER}' and trashed = false")
        if r:
            fid = r[0]["id"]
        else:
            fid = self.svc.files().create(body={"name": nombre, "mimeType": FOLDER, "parents": [padre]},
                                          fields="id").execute()["id"]
        self._cache[clave] = fid
        return fid

    _crear_sub = _buscar_o_crear

    def carpeta(self, ruta: str) -> str:
        fid = self.raiz_id
        for parte in PurePosixPath(ruta).parts:
            fid = self._buscar_o_crear(fid, parte)
        return fid

    def listar(self, carpeta_id):
        return [Archivo(f["id"], f["name"], int(f.get("size", 0)), f.get("md5Checksum", ""))
                for f in self._q(f"'{carpeta_id}' in parents and trashed = false and mimeType != '{FOLDER}'")]

    def subcarpetas(self, carpeta_id):
        return {f["name"]: f["id"] for f in self._q(f"'{carpeta_id}' in parents and trashed = false and mimeType = '{FOLDER}'")}

    def subir(self, local, carpeta_id, nombre=None):
        from googleapiclient.http import MediaFileUpload

        local = Path(local)
        nombre = nombre or local.name
        mime = mimetypes.guess_type(nombre)[0] or "application/octet-stream"
        media = MediaFileUpload(str(local), mimetype=mime, resumable=True, chunksize=8 * 1024 * 1024)
        existente = [a for a in self.listar(carpeta_id) if a.nombre == nombre]
        if existente:
            req = self.svc.files().update(fileId=existente[0].id, media_body=media, fields="id,name,size,md5Checksum")
        else:
            req = self.svc.files().create(body={"name": nombre, "parents": [carpeta_id]}, media_body=media,
                                          fields="id,name,size,md5Checksum")
        resp = None
        while resp is None:
            _, resp = req.next_chunk(num_retries=5)
        return Archivo(resp["id"], resp["name"], int(resp.get("size", 0)), resp.get("md5Checksum", ""))

    def bajar(self, archivo_id, local):
        from googleapiclient.http import MediaIoBaseDownload

        local = Path(local)
        local.parent.mkdir(parents=True, exist_ok=True)
        tmp = local.with_name(local.name + ".bajando")
        with open(tmp, "wb") as fh:
            dl = MediaIoBaseDownload(fh, self.svc.files().get_media(fileId=archivo_id), chunksize=16 * 1024 * 1024)
            done = False
            while not done:
                _, done = dl.next_chunk(num_retries=5)
        tmp.replace(local)
        return local

    def info(self, archivo_id):
        try:
            f = self.svc.files().get(fileId=archivo_id, fields="id,name,size,md5Checksum,trashed").execute()
        except Exception:
            return None
        if f.get("trashed"):
            return None
        return Archivo(f["id"], f["name"], int(f.get("size", 0)), f.get("md5Checksum", ""))

    def renombrar(self, item_id, nombre):
        self.svc.files().update(fileId=item_id, body={"name": nombre}).execute()

    def eliminar(self, archivo_id):
        # A la papelera de Drive (recuperable 30 días), no borrado permanente.
        self.svc.files().update(fileId=archivo_id, body={"trashed": True}).execute()

    def enlace_carpeta(self, carpeta_id):
        return f"https://drive.google.com/drive/folders/{carpeta_id}"


def crear(cfg, interactivo: bool = False) -> Almacen:
    d = cfg["drive"]
    if d["modo"] == "local":
        if not d["local_dir"]:
            raise RuntimeError("drive.modo = 'local' requiere drive.local_dir")
        return AlmacenLocal(cfg.ruta_relativa(d["local_dir"]))
    return AlmacenGoogle(cfg.ruta_relativa(d["cliente_oauth"]), cfg.ruta_relativa(d["token"]),
                         d["carpeta_raiz"], d.get("carpeta_raiz_id", ""), interactivo=interactivo)
