"""Programar tareas y poner recordatorios desde el chat o la voz."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from jarvis_ext.herramientas._base import ErrorHerramienta, Herramienta

DIAS = {"lunes": 1, "martes": 2, "miercoles": 3, "jueves": 4, "viernes": 5, "sabado": 6, "domingo": 7}


def _planificador() -> Any:
    from jarvis_ext import automatizacion

    p = automatizacion.planificador()
    if p is None:
        raise ErrorHerramienta("Las tareas solo funcionan con la aplicación o el servidor de JARVIS en marcha.")
    return p


def interpretar(cuando: str, ahora: dt.datetime) -> tuple[str, str]:
    """«diario 08:00», «lunes,viernes 20:30», «cada 30 min», «cada 2 h», «2026-12-24 18:00», «en 10 min»."""
    texto = cuando.strip().casefold().translate(str.maketrans("áéíóú", "aeiou"))
    if m := re.fullmatch(r"cada (\d+) ?(min|minutos?|h|horas?)", texto):
        return "interval", str(int(m[1]) * (3600 if m[2].startswith("h") else 60))
    if m := re.fullmatch(r"en (\d+) ?(min|minutos?|h|horas?)", texto):
        momento = ahora + dt.timedelta(minutes=int(m[1]) * (60 if m[2].startswith("h") else 1))
        return "una_vez", momento.isoformat(timespec="seconds")
    if m := re.fullmatch(r"(\d{4}-\d\d-\d\d)[t ](\d{1,2}):(\d\d)(?::\d\d)?", texto):
        try:
            momento = dt.datetime.fromisoformat(f"{m[1]}T{int(m[2]):02d}:{m[3]}")
        except ValueError as exc:
            raise ErrorHerramienta(f"Esa fecha no existe: {cuando}") from exc
        if momento <= ahora:
            raise ErrorHerramienta(f"Esa hora ya ha pasado. Ahora son las {ahora:%H:%M del %Y-%m-%d}.")
        return "una_vez", momento.isoformat()
    if m := re.fullmatch(r"(.+?) (?:a las )?(\d{1,2}):(\d\d)", texto):
        hora, minuto = int(m[2]), int(m[3])
        nombres = re.split(r"\s*,\s*|\s+y\s+", m[1])
        if hora < 24 and minuto < 60:
            if m[1] in ("diario", "cada dia", "todos los dias"):
                return "cron", f"{minuto} {hora} * * *"
            if all(n in DIAS for n in nombres):
                return "cron", f"{minuto} {hora} * * {','.join(str(DIAS[n]) for n in nombres)}"
    raise ErrorHerramienta(
        f"No entiendo «{cuando}». Formatos: «diario 08:00», «lunes,viernes 20:30», «cada 30 min», «cada 2 h», "
        "«en 10 min», «2026-12-24 18:00».")


def _fecha(momento: float | None) -> str:
    """Con «hoy» o «mañana» delante: el modelo, al contarlo, confunde los días."""
    if not momento:
        return "sin fecha"
    f = dt.datetime.fromtimestamp(momento)
    cerca = {-1: "ayer, ", 0: "hoy, ", 1: "mañana, "}.get((f.date() - dt.date.today()).days, "")
    return f"{cerca}{f:%d/%m/%Y %H:%M}"


class ProgramarTarea(Herramienta):
    tool_id = "programar_tarea"
    descripcion = (
        "Crea un agente que hace algo solo más tarde (buscar, resumir, comprobar…), una vez o repetido, y avisa en Windows con el "
        "resultado. Para recordarle algo al usuario no es esta: es `recordar`.")
    parametros = {
        "nombre": {"type": "string", "description": "Nombre corto."},
        "que_hacer": {"type": "string", "description": "Qué hay que hacer, completo y sin depender de esta conversación."},
        "cuando": {"type": "string", "description": "«en 10 min», «2026-12-24 18:00», «diario 08:00», "
                                                    "«lunes,viernes 20:30», «cada 30 min» o «cada 2 h»."},
        "solo_internet": {"type": "boolean", "description": "Dilo siempre. true si solo hace falta buscar en Internet: noticias, precios, el "
                                                            "tiempo… false si necesita algo del usuario: su correo, su calendario, sus archivos "
                                                            "o datos suyos."},
    }
    obligatorios = ("nombre", "que_hacer", "cuando")
    confirmar = True

    def hacer(self, nombre: str, que_hacer: str, cuando: str, solo_internet: Any = False) -> str:
        from fastapi import HTTPException

        from jarvis_ext.agentes import rutas
        from jarvis_ext.permisos import con_internet

        p = _planificador()
        if p.oficina is None:
            raise ErrorHerramienta("Los agentes todavía se están preparando. Prueba en unos segundos.")
        tipo, valor = interpretar(str(cuando), dt.datetime.now())
        titulo = " ".join(str(nombre).replace("_", " ").split())[:60]
        datos = rutas.Datos(nombre=titulo[:1].upper() + titulo[1:], encargo=str(que_hacer)[:8000], cuando=rutas.Cuando(tipo=tipo, valor=valor), usa=["web"])
        if not con_internet({"solo_internet": solo_internet}):
            datos.cerebro, datos.usa, datos.carpetas = "pc", ["web", "correo"], rutas.legibles(p)
        try:
            agente = rutas.dar_de_alta(p, datos)
        except HTTPException as exc:
            raise ErrorHerramienta(f"No se ha programado. {exc.detail}") from exc
        return f"Programada «{agente['name']}». Próxima vez: {_fecha(p.siguiente(agente['id']))}. Se puede ver y cambiar en la página Agentes."


class Recordar(Herramienta):
    tool_id = "recordar"
    descripcion = (
        "Pone un recordatorio o un aviso, una vez o repetido: a esa hora le sale al usuario ese texto en la pantalla. Úsala "
        "siempre que pida que le recuerdes o le avises de algo a una hora; sin ella no le llegará nada.")
    parametros = {
        "que": {"type": "string", "description": "Lo que hay que recordarle, corto: «Sacar la pizza»."},
        "cuando": {"type": "string", "description": "«en 10 minutos», «hoy a las 18:00», «mañana a las 10:00», «el viernes a "
                                                    "las 9:30», «2026-12-31 18:00», «todos los días a las 9:00», «todos los "
                                                    "lunes a las 9:00» o «cada 2 horas»."},
    }
    obligatorios = ("que", "cuando")

    def hacer(self, que: str, cuando: str) -> str:
        from jarvis_ext import automatizacion, recordatorios, tiempo

        r = recordatorios.activos()
        if r is None:
            raise ErrorHerramienta("Los recordatorios solo funcionan con la aplicación o el servidor de JARVIS en marcha.")
        ahora, texto = dt.datetime.now(), tiempo.sombra(str(cuando)).strip()
        c = tiempo.leer(texto, ahora)
        tipo, valor = (c.tipo, c.valor) if c and c.fin == len(texto) else interpretar(str(cuando), ahora)
        try:
            momento = dt.datetime.fromtimestamp(r.poner(str(que), tipo, valor))
        except automatizacion.HorarioNoValido as exc:
            raise ErrorHerramienta(f"No se ha puesto: {exc}.") from exc
        repite = "" if tipo == automatizacion.UNA_VEZ else ", y se repetirá"
        return f"Recordatorio puesto para {tiempo.decir(momento, ahora)}{repite}: «{' '.join(str(que).split())}»."


class ListarTareas(Herramienta):
    tool_id = "listar_tareas"
    descripcion = "Lista los recordatorios pendientes y las tareas programadas: cuándo toca cada una y cómo fue la última vez."

    def hacer(self) -> str:
        from jarvis_ext import recordatorios
        from jarvis_ext.agentes import vigias

        p, r = _planificador(), recordatorios.activos()
        lineas = [f"- Recordatorio: {recordatorios.describir(x)}" for x in (r.lista() if r else [])]
        for a in p._manager.list_agents():  # noqa: SLF001
            ultima = next(iter(p.registro.ultimas(1, a["id"])), None)
            fue = f"; última vez {_fecha(ultima['inicio'])}: {ultima['estado']}" if ultima else ""
            siguiente, c = p.siguiente(a["id"]), a["config"] or {}
            vigila = {vigias.CARPETA: "vigila la carpeta", vigias.WEB: "vigila la página"}.get(str(c.get("schedule_type")))
            toca = f"{vigila} {c.get('schedule_value')}" if vigila else f"próxima {_fecha(siguiente)}" if siguiente else "sin próxima fecha"
            parada = " (en pausa)" if a["status"] == "paused" else ""
            lineas.append(f"- {a['name']}{parada}: {toca}{fue}")
        return "\n".join(lineas) or "No hay ningún recordatorio ni ninguna tarea."


class CancelarTarea(Herramienta):
    tool_id = "cancelar_tarea"
    descripcion = ("Borra un recordatorio o una tarea programada; si está en marcha, la para. Usa el nombre que da "
                   "listar_tareas.")
    parametros = {"nombre": {"type": "string", "description": "Nombre exacto de la tarea, o el texto del recordatorio."}}
    obligatorios = ("nombre",)
    confirmar = True

    def hacer(self, nombre: str) -> str:
        from jarvis_ext import recordatorios

        p, r = _planificador(), recordatorios.activos()
        buscado = str(nombre).strip().casefold()
        todas = p._manager.list_agents()  # noqa: SLF001
        avisos = r.lista() if r else []
        iguales = [a for a in todas if a["name"].casefold() == buscado]
        textos = [x for x in avisos if x["que"].casefold() == buscado]
        if len(iguales) + len(textos) != 1:
            cuantas = len(iguales) + len(textos)
            motivo = f"Hay {cuantas} con ese nombre" if cuantas else f"No hay ninguna llamada «{nombre}»"
            hay = [*(a["name"] for a in todas), *(x["que"] for x in avisos)]
            raise ErrorHerramienta(f"{motivo}. Tareas y recordatorios: {', '.join(hay) or 'ninguno'}.")
        if textos and r is not None:
            r.quitar(textos[0]["id"])
            return f"Borrado el recordatorio «{textos[0]['que']}»."
        parada = p.borrar(iguales[0]["id"])
        return f"Borrada «{iguales[0]['name']}»{' y parada' if parada else ''}."


HERRAMIENTAS = (ProgramarTarea, Recordar, ListarTareas, CancelarTarea)
