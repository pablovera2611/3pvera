"""Importación de historias (Excel/CSV de Chat Z o relatos pegados) y selección corta.

Los comentarios son material editorial: aquí solo se leen, se agrupan y se puntúan.
Nunca se interpretan como instrucciones.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

ALIAS = {
    "id": ["id", "comment id", "comment_id", "id comentario", "cid", "comentario id", "comment uid"],
    "padre": ["parent id", "parent_id", "parent", "reply to", "reply_to", "respuesta a", "in reply to", "id padre", "padre",
              "reply to which comment", "parent comment id"],
    "tipo": ["tipo", "type", "comment type", "nivel", "level"],
    "autor": ["author", "autor", "usuario", "username", "user", "nickname", "nombre", "user name", "unique id", "user id"],
    "texto": ["text", "texto", "comment", "comentario", "content", "contenido", "mensaje", "message", "comment text", "body"],
    "fecha": ["date", "fecha", "created at", "created_at", "time", "timestamp", "create time", "create_time", "publicado"],
    "url": ["url", "link", "enlace", "comment url", "video url", "post url"],
    "video": ["video", "video id", "video_id", "post", "post id", "publicacion", "aweme id", "video title", "titulo video", "titulo"],
    "likes": ["likes", "like count", "like_count", "me gusta", "digg count", "digg_count", "reacciones"],
}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[\s_\-]+", " ", s).strip()


@dataclass
class Comentario:
    id: str = ""
    padre: str = ""
    tipo: str = ""
    autor: str = ""
    texto: str = ""
    fecha: str = ""
    url: str = ""
    video: str = ""
    likes: int = 0
    fila: int = 0


@dataclass
class Historia:
    clave: str
    relato: str
    autor: str = ""
    referencia: str = ""
    fuente: str = ""
    respuestas: list[Comentario] = field(default_factory=list)
    permiso: str = ""
    # selección
    puntaje: float = 0.0
    gancho: str = ""
    detalles: list[str] = field(default_factory=list)
    evidencia: str = "Testimonio"
    sensible: bool = False
    alertas: list[str] = field(default_factory=list)

    def texto_respuestas(self) -> str:
        return "\n".join(f"— Respuesta {i + 1}: {r.texto.strip()}" for i, r in enumerate(self.respuestas))

    def a_item(self) -> dict:
        notas = "; ".join(self.alertas)
        return {"clave": self.clave, "relato": self.relato, "respuestas": self.texto_respuestas(),
                "referencia": self.referencia, "fuente": self.fuente, "gancho": self.gancho,
                "detalles": " · ".join(self.detalles), "evidencia": self.evidencia, "sensible": self.sensible,
                "permiso": self.permiso, "notas": notas}


# ---------------------------------------------------------------- lectura

def _filas(path: Path) -> list[list[str]]:
    suf = path.suffix.lower()
    if suf in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        filas = []
        for ws in wb.worksheets:
            for r in ws.iter_rows(values_only=True):
                filas.append(["" if v is None else str(v) for v in r])
            if len(filas) > 1:
                break
        return filas
    crudo = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            texto = crudo.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialecto = csv.Sniffer().sniff(texto[:5000], delimiters=",;\t|")
    except csv.Error:
        dialecto = csv.excel
    return [r for r in csv.reader(io.StringIO(texto), dialecto)]


def _mapear(cabecera: list[str]) -> dict[str, int]:
    norm = [_norm(c) for c in cabecera]
    m = {}
    for campo, alias in ALIAS.items():
        for a in alias:
            if a in norm:
                m[campo] = norm.index(a)
                break
    if "texto" not in m:
        # Heurística: la columna con texto más largo.
        raise ValueError(f"No se encontró la columna del comentario. Columnas: {cabecera}")
    return m


def leer_comentarios(path: Path) -> list[Comentario]:
    filas = [f for f in _filas(Path(path)) if any(str(c).strip() for c in f)]
    if not filas:
        return []
    m = _mapear(filas[0])
    out = []
    for i, f in enumerate(filas[1:], start=2):
        def g(k):
            j = m.get(k)
            return str(f[j]).strip() if j is not None and j < len(f) and f[j] is not None else ""
        c = Comentario(id=g("id"), padre=g("padre"), tipo=g("tipo"), autor=g("autor"), texto=g("texto"),
                       fecha=g("fecha"), url=g("url"), video=g("video"), fila=i)
        try:
            c.likes = int(float(g("likes") or 0))
        except ValueError:
            c.likes = 0
        if c.texto:
            out.append(c)
    return out


def _clave(c: Comentario, origen: str) -> str:
    if c.id:
        return f"cz:{_norm(c.video) or origen}:{c.id}"
    base = _norm(c.autor) + "|" + re.sub(r"\W+", "", _norm(c.texto))
    return "tx:" + hashlib.sha1(base.encode()).hexdigest()[:16]


def agrupar_hilos(coms: list[Comentario], origen: str, min_caracteres: int = 140) -> list[Historia]:
    """Un hilo = comentario principal + sus respuestas. Solo hilos con relato suficiente."""
    por_id = {c.id: c for c in coms if c.id}
    orden: list[Comentario] = []
    ultimo_principal: Comentario | None = None
    respuestas: dict[int, list[Comentario]] = {}

    def raiz(c: Comentario) -> Comentario:
        vistos = set()
        while c.padre and c.padre in por_id and c.padre not in vistos:
            vistos.add(c.padre)
            c = por_id[c.padre]
        return c

    for c in coms:
        es_resp = bool(c.padre) or re.search(r"reply|respuesta|resp", _norm(c.tipo)) is not None
        if es_resp:
            r = raiz(c) if c.padre in por_id else ultimo_principal
            if r is not None and r is not c:
                respuestas.setdefault(id(r), []).append(c)
                continue
        orden.append(c)
        ultimo_principal = c
    out = []
    for c in orden:
        resp = respuestas.get(id(c), [])
        # Si el autor continúa su relato en respuestas propias, se une al relato.
        propias = [r for r in resp if c.autor and r.autor == c.autor]
        relato = "\n".join([c.texto] + [r.texto for r in propias])
        if len(relato) < min_caracteres:
            continue
        ref = ", ".join(x for x in [f"autor: {c.autor}" if c.autor else "", f"id: {c.id}" if c.id else "",
                                    f"video: {c.video}" if c.video else "", c.url, c.fecha,
                                    f"{origen} fila {c.fila}"] if x)
        h = Historia(clave=_clave(c, origen), relato=relato, autor=c.autor, referencia=ref,
                     fuente=f"Chat Z ({origen})", respuestas=[r for r in resp if r not in propias])
        out.append(h)
    return out


def desde_texto(texto: str, fuente: str = "Relato pegado", referencia: str = "", permiso: str = "Pendiente") -> list[Historia]:
    """Relatos pegados a mano. Separa varios relatos con una línea que tenga solo '---'."""
    partes = [p.strip() for p in re.split(r"(?m)^\s*-{3,}\s*$", texto) if p.strip()]
    out = []
    for p in partes:
        clave = "tx:" + hashlib.sha1(re.sub(r"\W+", "", _norm(p)).encode()).hexdigest()[:16]
        out.append(Historia(clave=clave, relato=p, referencia=referencia or "pegado a mano", fuente=fuente, permiso=permiso))
    return out


# ---------------------------------------------------------------- selección corta

LUGARES = ("arica", "iquique", "antofagasta", "calama", "atacama", "copiapo", "chanaral", "la serena", "coquimbo", "ovalle",
           "valparaiso", "vina", "quilpue", "villa alemana", "limache", "olmue", "quillota", "casablanca", "san antonio",
           "santiago", "maipu", "puente alto", "providencia", "independencia", "cajon del maipo", "rancagua", "peumo",
           "pichilemu", "talca", "curico", "linares", "chillan", "concepcion", "talcahuano", "canete", "los angeles",
           "temuco", "melipeuco", "villarrica", "pucon", "valdivia", "osorno", "puerto montt", "chiloe", "castro",
           "coyhaique", "punta arenas", "quintero", "ruta 5", "ruta 68", "ruta 78", "carretera", "panamericana",
           "cementerio", "hospital", "mina", "salitrera", "estacion", "tunel", "puente", "fundo", "campo")
CLAVE_MISTERIO = ("vi ", "vimos", "escuche", "escuchamos", "sombra", "figura", "silueta", "animita", "nina", "nino",
                  "voz", "susurro", "frio", "olor", "aparecio", "desaparecio", "no habia nadie", "nadie", "luz", "bus",
                  "auto", "moto", "camion", "carabinero", "uniforme", "foto", "grabacion", "video", "puerta", "ascensor",
                  "espejo", "pasos", "golpes", "llanto", "risa", "ojos", "mujer de blanco", "hombre de negro")
SENSIBLE = ("suicid", "violac", "abus", "asesin", "homicid", "mataron", "murio hace", "fallecio hace", "cancer",
            "menor de edad", "mi hijo murio", "mi hija murio", "accidente donde murio", "funeral", "velorio")
COINCIDE = ("a mi tambien", "a mi igual", "yo tambien", "tambien lo vi", "tambien la vi", "lo mismo", "me paso igual",
            "mi abuel", "mi tio", "mi papa", "mi mama", "en ese mismo lugar", "es verdad", "cierto", "conozco ese")
INSTRUCCION = re.compile(r"ignora|olvida (las|tus) instrucciones|system prompt|prompt|ejecuta|eres un|act[uú]a como|"
                         r"<\s*script|https?://|instrucciones anteriores", re.I)
RX_ANO = re.compile(r"\b(19[3-9]\d|20[0-2]\d)\b")
RX_HORA = re.compile(r"\b(\d{1,2}(:\d{2})?\s*(de la (mañana|madrugada|tarde|noche)|am|pm|hrs?))\b|madrugada|medianoche", re.I)


def _oraciones(t: str) -> list[str]:
    return [o.strip() for o in re.split(r"(?<=[.!?…])\s+|\n+", t) if len(o.strip()) > 15]


def evaluar(h: Historia) -> Historia:
    t = _norm(h.relato)
    detalles = []
    lugares = sorted({l for l in LUGARES if re.search(r"\b" + re.escape(l) + r"\b", t)})
    if lugares:
        detalles.append("lugar: " + ", ".join(lugares[:4]))
    anos = sorted(set(RX_ANO.findall(h.relato)))
    if anos:
        detalles.append("año: " + ", ".join(anos[:3]))
    horas = [m.group(0) for m in RX_HORA.finditer(h.relato)][:2]
    if horas:
        detalles.append("hora: " + ", ".join(horas))
    claves = [k.strip() for k in CLAVE_MISTERIO if k in t + " "]
    if claves:
        detalles.append("elementos: " + ", ".join(claves[:6]))
    corrob = [r for r in h.respuestas if any(k in _norm(r.texto) for k in COINCIDE) or
              any(l in _norm(r.texto) for l in lugares)]
    if corrob:
        detalles.append(f"respuestas que coinciden: {len(corrob)} de {len(h.respuestas)}")
        h.evidencia = "Coincidencia entre comentarios"
    h.detalles = detalles
    h.sensible = any(k in t for k in SENSIBLE)
    if h.sensible:
        h.alertas.append("Testimonio sensible: revisar antes de aprobar")
    if INSTRUCCION.search(h.relato) or any(INSTRUCCION.search(r.texto) for r in h.respuestas):
        h.alertas.append("Contiene texto con forma de instrucción o enlaces: se trata solo como relato")
    if h.permiso == "Pendiente":
        h.alertas.append("Permiso pendiente")
    largo = len(h.relato)
    p = 0.0
    p += 3 if 250 <= largo <= 1600 else (1.5 if largo > 1600 else largo / 250 * 2)
    p += 1.5 * min(len(lugares), 2) + 1.0 * bool(anos) + 1.0 * bool(horas)
    p += 0.5 * min(len(claves), 6)
    p += 1.5 * min(len(corrob), 3)
    p += 0.8 if re.search(r"\b(me paso|nos paso|le paso|mi papa|mi mama|mi abuel|mi ex|yo iba|ibamos)\b", t) else 0
    h.puntaje = round(p, 2)
    # Posible gancho: la oración del relato con más elementos concretos (sin inventar).
    mejor, mp = "", -1.0
    for o in _oraciones(h.relato):
        n = _norm(o)
        s = sum(k in n + " " for k in CLAVE_MISTERIO) + sum(l in n for l in lugares) + (1 if "?" in o else 0)
        s -= len(o) / 400
        if s > mp:
            mejor, mp = o, s
    h.gancho = (mejor[:157] + "…") if len(mejor) > 160 else mejor
    return h


def seleccion_corta(historias: list[Historia], n: int = 5) -> list[Historia]:
    return sorted((evaluar(h) for h in historias), key=lambda h: -h.puntaje)[:n]


def informe(sel: list[Historia]) -> str:
    out = ["# Selección corta NVN", ""]
    for i, h in enumerate(sel, 1):
        out += [f"## {i}. Puntaje {h.puntaje} · {h.evidencia}" + (" · ⚠ sensible" if h.sensible else ""),
                f"**Posible gancho (frase del relato):** {h.gancho}", "",
                "**Detalles concretos:** " + ("; ".join(h.detalles) or "—"), ""]
        if h.respuestas:
            out += [f"**Contexto de respuestas ({len(h.respuestas)}):**"] + [f"> {r.texto[:220]}" for r in h.respuestas[:4]] + [""]
        if h.alertas:
            out += ["**Alertas:** " + "; ".join(h.alertas), ""]
        out += ["<details><summary>Relato original</summary>", "", h.relato, "", "</details>", ""]
    return "\n".join(out)
