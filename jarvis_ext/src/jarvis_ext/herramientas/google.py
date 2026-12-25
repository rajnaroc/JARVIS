"""Correo y calendario de Google, solo lectura (ver jarvis_ext/google.py)."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any
from urllib.parse import quote

from jarvis_ext import google
from jarvis_ext.herramientas._base import ErrorHerramienta, Herramienta, entero
from jarvis_ext.herramientas.conexiones import donde_mirar

MAX_TEXTO = 8000
_TAMBIEN = " con buscar_en_lo_mio si está en sus documentos o en sus chats"
_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def _pedir(url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        return google.pedir(url, params)
    except google.SinConectar as exc:
        raise ErrorHerramienta(f"{exc}.{' Antes de contestar, mira' + _TAMBIEN if donde_mirar() else ''}") from None
    except google.ErrorGoogle as exc:
        raise ErrorHerramienta(str(exc)) from None


def _verdadero(valor: Any) -> bool:
    return valor is True or str(valor).strip().casefold() in ("true", "sí", "si", "1")


def _fecha(ms: Any) -> str:
    """De la hora en que lo recibió Google, no de la cabecera Date, que la escribe quien lo manda."""
    try:
        d = dt.datetime.fromtimestamp(int(ms) / 1000)
    except (TypeError, ValueError, OSError, OverflowError):
        return "sin fecha"
    return f"{_DIAS[d.weekday()]} {d:%d/%m/%Y %H:%M}"


class BuscarCorreo(Herramienta):
    tool_id = "buscar_correo"
    descripcion = (
        "Lista correos del Gmail del usuario: quién lo manda, asunto, fecha y un resumen. Solo lectura. Sin consulta, los de "
        "la bandeja de entrada de los últimos días. Para leer uno entero, usa leer_correo con su id."
    )
    parametros = {
        "consulta": {"type": "string", "description": "Opcional: palabras u operadores de Gmail, p. ej. from:banco factura"},
        "dias": {"type": "integer", "description": "Solo los de los últimos N días (1: último día). Sin consulta, 7"},
        "sin_leer": {"type": "boolean", "description": "Solo los no leídos"},
        "maximo": {"type": "integer", "description": "Cuántos, de 1 a 25 (10)"},
    }
    espera_s = 90.0

    def hacer(self, consulta: str = "", dias: Any = None, sin_leer: Any = False, maximo: Any = 10) -> str:
        consulta = str(consulta or "").strip()
        n = entero(dias, 0 if consulta else 7, 0, 3650)
        partes = [consulta or "in:inbox", f"newer_than:{n}d" if n else "", "is:unread" if _verdadero(sin_leer) else ""]
        lista = _pedir(f"{google.GMAIL}/messages",
                       {"q": " ".join(p for p in partes if p), "maxResults": entero(maximo, 10, 1, 25)})
        mensajes = lista.get("messages") or []
        if not mensajes:
            return "No hay correos que coincidan."
        lineas = [self._linea(str(m["id"])) for m in mensajes]
        mas = "\n(Hay más correos que coinciden; estos son los más recientes.)" if lista.get("nextPageToken") else ""
        return f"{len(lineas)} correos, del más nuevo al más antiguo:\n" + "\n".join(lineas) + mas

    @staticmethod
    def _linea(id_: str) -> str:
        from openjarvis.connectors.gmail import _extract_header

        m = _pedir(f"{google.GMAIL}/messages/{quote(id_, safe='')}",
                   {"format": "metadata", "metadataHeaders": ["From", "Subject"]})
        cabeceras = m.get("payload", {}).get("headers", [])
        nuevo = " [sin leer]" if "UNREAD" in (m.get("labelIds") or []) else ""
        return (f"- id {id_} | {_fecha(m.get('internalDate'))}{nuevo} | de {_extract_header(cabeceras, 'From') or '?'} | "
                f"{_extract_header(cabeceras, 'Subject') or '(sin asunto)'} | {str(m.get('snippet') or '')[:150]}")


class LeerCorreo(Herramienta):
    tool_id = "leer_correo"
    descripcion = "Lee un correo entero del Gmail del usuario, con el id que da buscar_correo. No abre los adjuntos. Solo lectura."
    parametros = {"id": {"type": "string", "description": "El id que da buscar_correo"}}
    obligatorios = ("id",)

    def hacer(self, id: Any) -> str:  # noqa: A002 - nombre del argumento que ve el modelo
        from openjarvis.connectors.gmail import _decode_body, _extract_header

        if not re.fullmatch(r"[0-9a-fA-F]{8,32}", str(id).strip()):
            raise ErrorHerramienta("Ese id no vale. Usa buscar_correo y copia el id que da")
        m = _pedir(f"{google.GMAIL}/messages/{str(id).strip()}", {"format": "full"})
        contenido = m.get("payload") or {}
        cabeceras = contenido.get("headers", [])
        texto = (_decode_body(contenido) or str(m.get("snippet") or "")).strip()
        if len(texto) > MAX_TEXTO:
            texto = texto[:MAX_TEXTO] + f"\n[Cortado: el correo tiene {len(texto)} caracteres]"
        lineas = [f"{nombre}: {_extract_header(cabeceras, c)}" for nombre, c in
                  (("De", "From"), ("Para", "To"), ("Copia", "Cc"), ("Asunto", "Subject")) if _extract_header(cabeceras, c)]
        lineas.append(f"Fecha: {_fecha(m.get('internalDate'))}")
        if nombres := _adjuntos(contenido):
            lineas.append("Adjuntos (sin abrir): " + ", ".join(nombres))
        return "\n".join(lineas) + f"\n\n{texto or '(sin texto)'}"


def _adjuntos(parte: dict[str, Any]) -> list[str]:
    propios = [str(parte["filename"])] if parte.get("filename") else []
    return propios + [n for p in parte.get("parts") or [] for n in _adjuntos(p)]


class VerCalendario(Herramienta):
    tool_id = "ver_calendario"
    descripcion = (
        "Eventos del Google Calendar del usuario: citas, reuniones, cumpleaños. Solo lectura. Úsala siempre que pregunte qué "
        "tiene un día o cuándo es algo suyo."
    )
    parametros = {
        "desde": {"type": "string", "description": "hoy, mañana o una fecha AAAA-MM-DD (hoy)"},
        "dias": {"type": "integer", "description": "Cuántos días desde esa fecha, de 1 a 60 (1)"},
        "texto": {"type": "string", "description": "Opcional: solo eventos que contengan esto"},
    }
    espera_s = 90.0

    def hacer(self, desde: Any = "hoy", dias: Any = 1, texto: Any = "") -> str:
        inicio = _dia(desde)
        fin = inicio + dt.timedelta(days=entero(dias, 1, 1, 60))
        params = {"timeMin": _hora_local(inicio), "timeMax": _hora_local(fin), "singleEvents": "true",
                  "orderBy": "startTime", "maxResults": 100}
        if str(texto or "").strip():
            params["q"] = str(texto).strip()
        calendarios = [c for c in _pedir(f"{google.CALENDARIO}/users/me/calendarList").get("items") or []
                       if c.get("selected") or c.get("primary")]
        eventos, fallos = [], []
        for c in calendarios:
            nombre = str(c.get("summaryOverride") or c.get("summary") or "?")
            try:
                r = google.pedir(f"{google.CALENDARIO}/calendars/{quote(str(c['id']), safe='')}/events", params)
            except google.ErrorGoogle as exc:
                fallos.append(f"No se ha podido leer el calendario «{nombre}»: {exc}")
                continue
            eventos += [_evento(e, "" if c.get("primary") else nombre) for e in r.get("items") or []
                        if e.get("status") != "cancelled"]
            if r.get("nextPageToken"):
                fallos.append(f"El calendario «{nombre}» tiene más de 100 eventos en esas fechas: faltan los últimos")
        ultimo = fin - dt.timedelta(days=1)
        rango = _dia_texto(inicio) + (f" a {_dia_texto(ultimo)}" if ultimo > inicio else "")
        lineas = [linea for _, linea in sorted(eventos)]
        cabeza = f"{len(lineas)} eventos, {rango}:" if lineas else rango if fallos else f"Sin eventos, {rango}."
        if not lineas and "chats de WhatsApp" in donde_mirar():
            cabeza += f" Si pregunta por algo que ha quedado con alguien, mira también{_TAMBIEN}."
        return "\n".join([cabeza, *lineas, *fallos])


def _dia(valor: Any) -> dt.date:
    t = str(valor or "hoy").strip().casefold()
    hoy = dt.date.today()
    fijos = {"hoy": 0, "today": 0, "mañana": 1, "manana": 1, "tomorrow": 1, "ayer": -1, "pasado mañana": 2}
    if t in fijos:
        return hoy + dt.timedelta(days=fijos[t])
    try:
        return dt.date.fromisoformat(t[:10])
    except ValueError:
        raise ErrorHerramienta(f"Fecha no válida: «{valor}». Usa hoy, mañana o AAAA-MM-DD (hoy es {hoy.isoformat()})") from None


def _hora_local(dia: dt.date) -> str:
    return dt.datetime.combine(dia, dt.time()).astimezone().isoformat()


def _dia_texto(d: dt.date) -> str:
    return f"{_DIAS[d.weekday()]} {d:%d/%m/%Y}"


def _evento(e: dict[str, Any], calendario: str) -> tuple[str, str]:
    """(para ordenar, línea). Las horas, en la de este PC."""
    ini, fin = e.get("start") or {}, e.get("end") or {}
    if ini.get("dateTime"):
        a = dt.datetime.fromisoformat(ini["dateTime"]).astimezone()
        b = dt.datetime.fromisoformat(fin.get("dateTime") or ini["dateTime"]).astimezone()
        hasta = f"{b:%H:%M}" if a.date() == b.date() else f"{_dia_texto(b.date())} {b:%H:%M}"
        orden, cuando = f"{a:%Y-%m-%dT%H:%M}", f"{_dia_texto(a.date())}, {a:%H:%M}–{hasta}"
    else:
        a1 = dt.date.fromisoformat(ini["date"])
        b1 = dt.date.fromisoformat(fin.get("date") or ini["date"]) - dt.timedelta(days=1)  # Google da el día siguiente
        orden = a1.isoformat()
        cuando = f"{_dia_texto(a1)}{f' a {_dia_texto(b1)}' if b1 > a1 else ''}, todo el día"
    extra = [f"en {e['location']}" if e.get("location") else "", f"calendario {calendario}" if calendario else "",
             " ".join(str(e.get("description") or "").split())[:200]]
    return orden, " | ".join([f"- {cuando}", str(e.get("summary") or "(sin título)"), *(x for x in extra if x)])


HERRAMIENTAS = (BuscarCorreo, LeerCorreo, VerCalendario)
