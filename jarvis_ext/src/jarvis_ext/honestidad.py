"""Si una acción no se ha hecho, la respuesta lo dice, aunque el modelo diga lo contrario.

El modelo, a veces, contesta «archivo creado» después de que se le deniegue crearlo. No se intenta adivinar si miente:
tras cada respuesta se mira qué herramientas que cambian algo no llegaron a funcionar, y se añade una nota.
"""

from __future__ import annotations

import functools
from typing import Any

from jarvis_ext import blindaje, permisos

ACCIONES = frozenset({
    *permisos.ESCRITURA, *permisos.TERMINAL, *permisos.GESTION_TAREAS, "abrir_aplicacion", "cerrar_aplicacion", "git_commit",
    "guardar_documento", "ordenar_archivos",
}) - {"listar_tareas"}
# Escribir o pulsar en una web solo se avisa si no se ha dejado: que un botón ya no esté es cosa de cada página.
EN_WEBS = frozenset({"escribir_web", "pulsar_web"})
NOMBRES = {"guardar_documento": "Guardar el documento", "ordenar_archivos": "Mover los archivos", "escribir_web": "Escribir en la web",
           "pulsar_web": "Pulsar en la web"}
AVISO = "⚠️ **No se ha hecho**"


def nota(resultados: list[Any]) -> str:
    """Lo que falló y no salió bien después con la misma herramienta. "" si no hay nada que avisar."""
    pendientes: dict[str, str] = {}
    for r in resultados:
        if r.tool_name not in ACCIONES and not (r.tool_name in EN_WEBS and (r.success or (r.metadata or {}).get("jarvis_motivo"))):
            continue
        if r.success:
            pendientes.pop(r.tool_name, None)
        else:
            motivo = (r.metadata or {}).get("jarvis_motivo") or " ".join(str(r.content).split())[:200] or "ha dado error"
            pendientes[r.tool_name] = motivo
    if not pendientes:
        return ""
    return f"{AVISO} (lo comprueba el sistema, no el modelo):\n" + "\n".join(
        f"- {NOMBRES.get(h, f'`{h}`')}: {m}" for h, m in pendientes.items())


def instalar() -> None:
    """Idempotente. En todos los agentes permitidos: el chat, la consola, la voz y las tareas pasan por `run`."""
    import openjarvis.agents  # noqa: F401 - registra los agentes
    from openjarvis.core.registry import AgentRegistry

    for nombre in blindaje.AGENTES:
        if AgentRegistry.contains(nombre):
            clase = AgentRegistry.get(nombre)
            if "run" in vars(clase) and not hasattr(clase.run, "_jarvis_original"):
                clase.run = _con_nota(clase.run)


def _con_nota(original: Any) -> Any:
    @functools.wraps(original)
    def run(self: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            resultado = original(self, *args, **kwargs)
        finally:
            permisos.terminar_charla()
        aviso = nota(getattr(resultado, "tool_results", None) or [])
        if aviso and AVISO not in (resultado.content or ""):  # un agente puede llamar al run de otro
            resultado.content = f"{resultado.content or ''}\n\n{aviso}".strip()
        return resultado

    run._jarvis_original = original  # type: ignore[attr-defined]
    return run


def desinstalar() -> None:
    """Deja los agentes como estaban (para los tests)."""
    from openjarvis.core.registry import AgentRegistry

    for nombre in blindaje.AGENTES:
        if AgentRegistry.contains(nombre):
            clase = AgentRegistry.get(nombre)
            original = getattr(vars(clase).get("run"), "_jarvis_original", None)
            if original is not None:
                clase.run = original
