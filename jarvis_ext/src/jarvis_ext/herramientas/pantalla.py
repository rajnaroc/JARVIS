"""Mirar la pantalla del PC. Siempre pide permiso (permisos.py): JARVIS solo mira cuando se lo pides y dices que sí."""

from __future__ import annotations

from jarvis_ext import imagenes
from jarvis_ext.herramientas._base import ErrorHerramienta, Herramienta


class VerPantalla(Herramienta):
    tool_id = "ver_pantalla"
    descripcion = (
        "Mira lo que hay ahora en la pantalla del ordenador. Úsala solo si el usuario te pregunta por algo que tiene en "
        "la pantalla (un error, una ventana, un texto) y no ha adjuntado ninguna imagen: las adjuntas ya las ves.")
    confirmar = True

    def hacer(self) -> str:
        try:
            id_ = imagenes.guardar(imagenes.capturar())
        except imagenes.ErrorImagen as exc:
            raise ErrorHerramienta(str(exc)) from exc
        return f"[imagen:{id_}]\nEsta es la pantalla del usuario ahora mismo."


HERRAMIENTAS = (VerPantalla,)
