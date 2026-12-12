"""PowerShell con límites. Cada orden la aprueba una persona (permisos.py)."""

from __future__ import annotations

import base64
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import psutil

from jarvis_ext.herramientas._base import ErrorHerramienta, Herramienta, entero

SALIDA_MAX = 20_000  # caracteres que se devuelven al modelo
# Variables que recibe la orden: las básicas de Windows, sin claves ni tokens del entorno.
ENTORNO = (
    "PATH", "PATHEXT", "SystemRoot", "SystemDrive", "COMSPEC", "TEMP", "TMP", "USERPROFILE", "USERNAME",
    "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA", "APPDATA", "ProgramData", "ProgramFiles", "ProgramFiles(x86)",
    "PSModulePath", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "COMPUTERNAME",
)


def matar_arbol(pid: int) -> None:
    """Termina un proceso y todos sus descendientes."""
    try:
        padre = psutil.Process(pid)
        familia = [*padre.children(recursive=True), padre]
    except psutil.Error:
        return
    for p in familia:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(familia, timeout=5)


class PowerShell(Herramienta):
    tool_id = "powershell"
    descripcion = (
        "Ejecuta una orden de PowerShell en el ordenador del usuario y devuelve su salida. También sirve para "
        "lanzar scripts de Python, tests y herramientas de desarrollo. El usuario tiene que aprobar cada orden."
    )
    parametros = {
        "orden": {"type": "string", "description": "Orden o script de Windows PowerShell 5.1."},
        "carpeta": {"type": "string", "description": "Carpeta absoluta donde ejecutarla (opcional)."},
        "segundos": {"type": "integer", "description": "Tiempo máximo (60 por defecto, hasta 300)."},
    }
    obligatorios = ("orden",)
    confirmar = True
    espera_s = 320.0  # más que el máximo de la orden: quien corta es hacer(), que mata el proceso
    capacidades = ("code:execute",)

    def hacer(self, orden: str, carpeta: str | None = None, segundos: Any = 60) -> str:
        if carpeta and not Path(carpeta).is_dir():
            raise ErrorHerramienta(f"No existe la carpeta {carpeta}")
        limite = entero(segundos, 60, 1, 300)
        guion = "[Console]::OutputEncoding=[Text.Encoding]::UTF8;$ProgressPreference='SilentlyContinue';" + orden
        args = ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                base64.b64encode(guion.encode("utf-16-le")).decode("ascii")]
        entorno = {k: os.environ[k] for k in ENTORNO if k in os.environ}
        # Salida a fichero: una tubería heredada por un nieto dejaría la espera colgada.
        with tempfile.TemporaryFile() as salida:
            try:
                p = subprocess.Popen(
                    args, stdin=subprocess.DEVNULL, stdout=salida, stderr=subprocess.STDOUT,
                    cwd=carpeta or os.environ.get("USERPROFILE"), env=entorno,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError as exc:
                raise ErrorHerramienta(f"No se ha podido ejecutar PowerShell: {exc}") from exc
            try:
                codigo = p.wait(timeout=limite)
            except subprocess.TimeoutExpired:
                matar_arbol(p.pid)
                raise ErrorHerramienta(f"Cortada a los {limite} s.\n{_leer(salida)}") from None
            texto = _leer(salida)
        if codigo != 0:
            raise ErrorHerramienta(f"La orden ha fallado (código {codigo}).\n{texto}")
        return texto or "(sin salida; código 0)"


def _leer(salida: Any) -> str:
    salida.seek(0)
    texto = salida.read(SALIDA_MAX * 4).decode("utf-8", errors="replace").replace("\r\n", "\n").strip()
    return texto if len(texto) <= SALIDA_MAX else texto[:SALIDA_MAX] + "\n... (salida cortada)"


HERRAMIENTAS = (PowerShell,)
