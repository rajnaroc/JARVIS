"""Programar tareas desde el chat o la voz."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from jarvis_ext.herramientas._base import ErrorHerramienta, Herramienta

DIAS = {"lunes": 1, "martes": 2, "miercoles": 3, "jueves": 4, "viernes": 5, "sabado": 6, "domingo": 7}
INSTRUCCIONES = (
    "Eres JARVIS y haces una tarea programada por el usuario. No está delante: no le preguntes nada. "
    "Usa las herramientas para obtener datos reales y no inventes. Contesta en español, breve: lo primero, el "
    "resultado, porque es lo que sale en el aviso. Si algo no se ha podido hacer, dilo."
)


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
    return f"{dt.datetime.fromtimestamp(momento):%d/%m/%Y %H:%M}" if momento else "sin fecha"


class ProgramarTarea(Herramienta):
    tool_id = "programar_tarea"
    descripcion = (
        "Programa una tarea o un recordatorio para más tarde, una vez o repetido. JARVIS la hará solo a su hora y "
        "avisará en Windows con el resultado.")
    parametros = {
        "nombre": {"type": "string", "description": "Nombre corto."},
        "que_hacer": {"type": "string", "description": "Qué hay que hacer, completo y sin depender de esta "
                                                       "conversación. Para un recordatorio: «Recuérdale que…»."},
        "cuando": {"type": "string", "description": "«en 10 min», «2026-12-24 18:00», «diario 08:00», "
                                                    "«lunes,viernes 20:30», «cada 30 min» o «cada 2 h»."},
    }
    obligatorios = ("nombre", "que_hacer", "cuando")
    confirmar = True

    def hacer(self, nombre: str, que_hacer: str, cuando: str) -> str:
        from openjarvis.core.config import load_config

        from jarvis_ext import automatizacion
        from jarvis_ext.permisos import GESTION_TAREAS

        p = _planificador()
        tipo, valor = interpretar(str(cuando), dt.datetime.now())
        try:
            automatizacion.validar(tipo, valor, p.cfg.intervalo_min_s)
        except automatizacion.HorarioNoValido as exc:
            raise ErrorHerramienta(f"No se ha programado: {exc}.") from exc
        gestor = p._manager  # noqa: SLF001
        if len(gestor.list_agents()) >= p.cfg.max_tareas:
            raise ErrorHerramienta(f"Ya hay {p.cfg.max_tareas} tareas o agentes, que es el máximo. Borra alguno.")
        agente = gestor.create_agent(str(nombre)[:80], "orchestrator", {
            "instruction": str(que_hacer), "system_prompt": INSTRUCCIONES, "schedule_type": tipo,
            "schedule_value": valor, "max_turns": 8,
            "tools": [h for h in load_config().tools.enabled if h not in GESTION_TAREAS],
        })
        p.register_agent(agente["id"])
        return f"Programada «{agente['name']}». Próxima vez: {_fecha(p.siguiente(agente['id']))}."


class ListarTareas(Herramienta):
    tool_id = "listar_tareas"
    descripcion = "Lista las tareas programadas, cuándo toca cada una y cómo fue la última vez."

    def hacer(self) -> str:
        p = _planificador()
        lineas = []
        for a in p._manager.list_agents():  # noqa: SLF001
            ultima = next(iter(p.registro.ultimas(1, a["id"])), None)
            fue = f"; última vez {_fecha(ultima['inicio'])}: {ultima['estado']}" if ultima else ""
            siguiente = p.siguiente(a["id"])
            toca = f"próxima {_fecha(siguiente)}" if siguiente else "sin próxima fecha"
            parada = " (en pausa)" if a["status"] == "paused" else ""
            lineas.append(f"- {a['name']}{parada}: {toca}{fue}")
        return "\n".join(lineas) or "No hay ninguna tarea."


class CancelarTarea(Herramienta):
    tool_id = "cancelar_tarea"
    descripcion = "Borra una tarea programada; si está en marcha, la para. Usa el nombre que da listar_tareas."
    parametros = {"nombre": {"type": "string", "description": "Nombre exacto de la tarea."}}
    obligatorios = ("nombre",)
    confirmar = True

    def hacer(self, nombre: str) -> str:
        from jarvis_ext import ejecuciones

        p = _planificador()
        todas = p._manager.list_agents()  # noqa: SLF001
        iguales = [a for a in todas if a["name"].casefold() == str(nombre).strip().casefold()]
        if len(iguales) != 1:
            motivo = f"Hay {len(iguales)} con ese nombre" if iguales else f"No hay ninguna llamada «{nombre}»"
            raise ErrorHerramienta(f"{motivo}. Tareas: {', '.join(a['name'] for a in todas) or 'ninguna'}.")
        id_ = iguales[0]["id"]
        p._manager.delete_agent(id_)  # noqa: SLF001
        p.deregister_agent(id_)
        parada = ejecuciones.cancelar(id_, "se ha borrado la tarea")
        return f"Borrada «{iguales[0]['name']}»{' y parada' if parada else ''}."


HERRAMIENTAS = (ProgramarTarea, ListarTareas, CancelarTarea)
