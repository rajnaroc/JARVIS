"""Música y volumen. Libres (permisos.py): se deshacen igual de fácil que se hacen."""

from __future__ import annotations

from typing import Any

from jarvis_ext import multimedia
from jarvis_ext.herramientas._base import ErrorHerramienta, Herramienta, entero


class Musica(Herramienta):
    tool_id = "musica"
    descripcion = (
        "Maneja lo que está sonando en el ordenador (Spotify, un vídeo del navegador…): pausar, seguir, pasar a la siguiente "
        "o volver a la anterior, y decir qué suena. No sabe buscar ni poner una canción concreta.")
    parametros = {"accion": {"type": "string", "enum": list(multimedia.ACCIONES),
                             "description": "«ver» dice qué suena, sin tocar nada."}}
    obligatorios = ("accion",)

    def hacer(self, accion: str) -> str:
        try:
            return multimedia.musica(str(accion))
        except multimedia.ErrorMultimedia as exc:
            raise ErrorHerramienta(str(exc)) from exc


class Volumen(Herramienta):
    tool_id = "volumen"
    descripcion = "Consulta o cambia el volumen del ordenador."
    parametros = {
        "accion": {"type": "string", "enum": ["ver", "poner", "subir", "bajar", "silenciar", "sonar"],
                   "description": "«sonar» quita el silencio."},
        "nivel": {"type": "integer", "description": "Con «poner», de 0 a 100. Con «subir» o «bajar», cuánto (10 si no se dice)."},
    }
    obligatorios = ("accion",)

    def hacer(self, accion: str, nivel: Any = None) -> str:
        try:
            return multimedia.volumen(str(accion), None if nivel in (None, "") else entero(nivel, 10, 0, 100))
        except multimedia.ErrorMultimedia as exc:
            raise ErrorHerramienta(str(exc)) from exc


HERRAMIENTAS = (Musica, Volumen)
