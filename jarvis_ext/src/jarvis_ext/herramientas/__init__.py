"""Herramientas propias de JARVIS. `registrar()` las añade al registro de OpenJarvis."""

from __future__ import annotations


def registrar() -> list[str]:
    """Registra las herramientas en ToolRegistry. Idempotente. Devuelve sus nombres."""
    from openjarvis.core.registry import ToolRegistry

    from jarvis_ext.herramientas import aplicaciones, archivos, conexiones, google, multimedia, pantalla, programar, sistema, tareas, terminal

    nombres = []
    for modulo in (sistema, archivos, aplicaciones, terminal, tareas, google, pantalla, multimedia, programar, conexiones):
        for clase in modulo.HERRAMIENTAS:
            if clase.tool_id not in ToolRegistry.keys():
                ToolRegistry.register_value(clase.tool_id, clase)
            nombres.append(clase.tool_id)
    return nombres
