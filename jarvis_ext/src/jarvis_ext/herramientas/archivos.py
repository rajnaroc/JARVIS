"""Listar, buscar y mover archivos. Las rutas las comprueba permisos.py antes de llegar aquí."""

from __future__ import annotations

import datetime as dt
import fnmatch
import os
import shutil
import time
from pathlib import Path
from typing import Any

from jarvis_ext.herramientas._base import ErrorHerramienta, Herramienta, entero

# Carpetas enormes y sin interés al buscar
SALTAR = frozenset({"node_modules", ".git", ".venv", "__pycache__", "$recycle.bin", ".uv"})


class ListarCarpeta(Herramienta):
    tool_id = "listar_carpeta"
    descripcion = "Lista el contenido de una carpeta (nombre, tamaño y fecha)."
    parametros = {"ruta": {"type": "string", "description": "Ruta absoluta de la carpeta, por ejemplo C:\\Users\\..."}}
    obligatorios = ("ruta",)

    def hacer(self, ruta: str) -> str:
        carpeta = Path(ruta)
        if not carpeta.is_dir():
            raise ErrorHerramienta(f"No existe la carpeta {ruta}")
        try:
            entradas = sorted(os.scandir(carpeta), key=lambda e: (not e.is_dir(), e.name.casefold()))
        except OSError as exc:
            raise ErrorHerramienta(f"No se puede leer {ruta}: {exc}") from exc
        filas = []
        for e in entradas[:200]:
            if e.is_dir():
                filas.append(f"[carpeta] {e.name}")
            else:
                s = e.stat(follow_symlinks=False)
                filas.append(f"{e.name} ({s.st_size:,} bytes, {dt.datetime.fromtimestamp(s.st_mtime):%Y-%m-%d %H:%M})")
        if len(entradas) > 200:
            filas.append(f"... y {len(entradas) - 200} más")
        return "\n".join(filas) or "La carpeta está vacía."


class BuscarArchivos(Herramienta):
    tool_id = "buscar_archivos"
    descripcion = "Busca archivos por nombre dentro de una carpeta y sus subcarpetas."
    parametros = {
        "carpeta": {"type": "string", "description": "Ruta absoluta donde buscar."},
        "patron": {"type": "string", "description": "Nombre o patrón, por ejemplo *.pdf o factura."},
        "maximo": {"type": "integer", "description": "Máximo de resultados (50 por defecto, hasta 200)."},
    }
    obligatorios = ("carpeta", "patron")
    limite_s = 20.0

    def hacer(self, carpeta: str, patron: str, maximo: Any = 50) -> str:
        if not Path(carpeta).is_dir():
            raise ErrorHerramienta(f"No existe la carpeta {carpeta}")
        patron = patron.casefold()
        if not any(c in patron for c in "*?["):
            patron = f"*{patron}*"
        n, fin, hallados = entero(maximo, 50, 1, 200), time.monotonic() + self.limite_s, []
        for base, carpetas, ficheros in os.walk(carpeta):  # no sigue enlaces: no sale de la carpeta
            carpetas[:] = [c for c in carpetas if c.casefold() not in SALTAR]
            hallados += [os.path.join(base, f) for f in ficheros if fnmatch.fnmatchcase(f.casefold(), patron)]
            if len(hallados) >= n:
                return "\n".join(hallados[:n]) + f"\n(parado en {n} resultados; puede haber más)"
            if time.monotonic() > fin:
                return "\n".join([*hallados, f"(búsqueda incompleta: parada a los {self.limite_s:.0f} s)"])
        return "\n".join(hallados) or "No se ha encontrado nada."


class MoverArchivo(Herramienta):
    tool_id = "mover_archivo"
    descripcion = "Mueve o renombra un archivo o carpeta. Crea la carpeta de destino si falta. Nunca sobrescribe."
    parametros = {
        "origen": {"type": "string", "description": "Ruta absoluta actual."},
        "destino": {"type": "string", "description": "Ruta absoluta nueva, incluido el nombre."},
    }
    obligatorios = ("origen", "destino")
    confirmar = True
    espera_s = 300.0
    capacidades = ("file:write",)

    def hacer(self, origen: str, destino: str) -> str:
        o, d = Path(origen), Path(destino)
        if not o.exists():
            raise ErrorHerramienta(f"No existe {origen}")
        if d.exists():
            raise ErrorHerramienta(f"Ya existe {destino}: no se sobrescribe")
        try:
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(o), str(d))
        except (OSError, shutil.Error) as exc:
            raise ErrorHerramienta(f"No se ha podido mover: {exc}") from exc
        return f"Movido a {d}"


HERRAMIENTAS = (ListarCarpeta, BuscarArchivos, MoverArchivo)
