"""Chats de WhatsApp exportados desde el móvil: el .txt, o el .zip que lo lleva dentro.

El conector de OpenJarvis solo entiende las fechas de Estados Unidos con AM/PM, y un chat de aquí le parece vacío. WhatsApp escribe la fecha
según el idioma y el móvil:

    25/12/26, 7:55 - Lucía: Hola              Android en español
    [25/12/26, 7:55:12] Lucía: Hola           iPhone
    12/25/26, 7:55 AM - Lucía: Hi             Android en inglés

Si no está claro cuál es el día y cuál el mes, se elige lo que deja los mensajes en orden. Cada día de cada chat es un documento: así se puede
preguntar por «la semana pasada», y al subir otra vez el mismo chat solo se añade lo nuevo.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import itertools
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePath

from openjarvis.connectors._stubs import Document

FUENTE = "whatsapp"
MAX_TEXTO = 80 * 1024 * 1024

_INVISIBLES = dict.fromkeys(map(ord, "\u200e\u200f\u202a\u202b\u202c\u2068\u2069\ufeff"))
_CUANDO = r"(\d{1,4})[./-](\d{1,2})[./-](\d{1,4}),?\s+(\d{1,2})[:.](\d{2})(?:[:.]\d{2})?(?:\s*([ap])\.?\s*m\b\.?)?"
_LINEA = re.compile(rf"(?:\[{_CUANDO}\]\s*|{_CUANDO}\s+[-–]\s+)(.*)", re.IGNORECASE)
_NOMBRE = re.compile(r"(?i)^(?:chat|conversaci[oó]n) de whatsapp (?:con |- )|^whatsapp chat (?:with |- )")
# Lo que WhatsApp pone en vez de una foto, un audio o un mensaje borrado.
_HUECO = re.compile(
    r"(?i)<(?:multimedia|archivo|media|attached|adjunto)\b.*>|(?:imagen|foto|v[ií]deo|audio|sticker|gif|documento|image|video|document|contact card) (?:omitid[oa]|omitted)"
    r"|(?:se elimin[oó] este mensaje|eliminaste este mensaje|this message was deleted|you deleted this message)\.?|null")


@dataclass(frozen=True, slots=True)
class Mensaje:
    cuando: dt.datetime  # la hora del móvil, sin zona
    quien: str
    texto: str


def abrir(nombre: str, datos: bytes) -> tuple[str, str] | None:
    """(nombre del chat, texto), o None si no es un .txt ni un .zip con uno."""
    if nombre.lower().endswith(".zip"):
        try:
            with zipfile.ZipFile(io.BytesIO(datos)) as z:
                dentro = next((i for i in z.infolist() if i.filename.lower().endswith(".txt") and "/" not in i.filename), None)
                if dentro is None or dentro.file_size > MAX_TEXTO:
                    return None
                datos = z.read(dentro)
                if not dentro.filename.lower().endswith("_chat.txt"):  # el iPhone siempre lo llama así
                    nombre = dentro.filename
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError):  # dañado o con contraseña
            return None
    elif not nombre.lower().endswith(".txt"):
        return None
    tallo = re.sub(r"\s*\(\d+\)$", "", PurePath(nombre).stem.translate(_INVISIBLES)).strip()  # «… (1).txt»: descargado dos veces
    return _NOMBRE.sub("", tallo).strip(), datos.decode("utf-8-sig", "replace")


def leer(texto: str) -> list[Mensaje]:
    """Los mensajes, en orden. Vacío si no es un chat exportado."""
    trozos: list[tuple[tuple[int, int, int], int, int, str]] = []
    for linea in texto.translate(_INVISIBLES).splitlines():
        m = _LINEA.match(linea.strip())
        if m is None:
            if trozos:  # un mensaje de varias líneas
                *resto, dicho = trozos[-1]
                trozos[-1] = (*resto, f"{dicho}\n{linea}")  # type: ignore[assignment]
            continue
        a, b, c, hora, minuto, medio = m.groups()[:6] if m[1] else m.groups()[6:12]
        h = int(hora) % 12 + (12 if medio.lower() == "p" else 0) if medio else int(hora)
        if h < 24 and int(minuto) < 60:
            trozos.append(((int(a), int(b), int(c)), h, int(minuto), m.groups()[-1]))
    dias = _ordenar([t[0] for t in trozos])
    salida = []
    for dia, (_, h, minuto, dicho) in zip(dias, trozos, strict=True) if dias else ():
        quien, sep, que = dicho.partition(": ")
        que = que.strip()
        if sep and len(quien) <= 80 and que and not _HUECO.fullmatch(que):  # sin «: » es un aviso de WhatsApp, no un mensaje
            salida.append(Mensaje(dt.datetime.combine(dia, dt.time(h, minuto)), quien.strip(), que))
    return salida


def _ordenar(partes: list[tuple[int, int, int]]) -> list[dt.date]:
    """¿Día/mes, mes/día o año-mes-día? El que valga para todas y dé menos saltos atrás; si empatan, como aquí."""
    mejor: tuple[int, list[dt.date]] | None = None
    for d, m, a in ((0, 1, 2), (1, 0, 2), (2, 1, 0)):
        try:
            fechas = [dt.date(p[a] + (2000 if p[a] < 100 else 0), p[m], p[d]) for p in partes]
        except ValueError:
            continue
        saltos = sum(y < x for x, y in itertools.pairwise(fechas))
        if mejor is None or saltos < mejor[0]:
            mejor = saltos, fechas
    return mejor[1] if mejor else []


def documentos(chat: str, mensajes: list[Mensaje]) -> Iterator[Document]:
    clave = hashlib.sha256(chat.casefold().encode()).hexdigest()[:12]
    for dia, grupo in itertools.groupby(sorted(mensajes, key=lambda m: m.cuando), key=lambda m: m.cuando.date()):
        suyos = list(grupo)
        yield Document(
            doc_id=f"{FUENTE}:{clave}:{dia}", source=FUENTE, doc_type="message", title=chat, thread_id=clave,
            content="\n".join(f"{m.cuando:%H:%M} {m.quien}: {m.texto}" for m in suyos),
            participants=sorted({m.quien for m in suyos}), timestamp=suyos[0].cuando.astimezone().astimezone(dt.UTC),
            metadata={"mensajes": len(suyos)})


def nombre_de(chat: str, mensajes: list[Mensaje]) -> str:
    """Si el archivo no dice de quién es el chat, se le llama como a quienes hablan en él."""
    if chat and chat.casefold() not in ("_chat", "chat"):
        return chat[:80]
    gente = sorted({m.quien for m in mensajes})
    return (" y ".join(gente) if len(gente) < 3 else f"Grupo de {len(gente)}: {', '.join(gente)}")[:80]
