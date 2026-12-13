"""JARVIS en segundo plano al entrar en Windows: `jarvisx inicio`.

Es una tarea del Programador de tareas, con tu usuario y sin permisos de administrador. Arranca solo el servidor, sin
ventana: hace falta para usar JARVIS desde el móvil y para las tareas programadas con la ventana cerrada. El modelo no
se carga hasta que se le pide algo, y la pausa de FrankyCoach funciona igual.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

TAREA = "JARVIS al iniciar"
_SIN_CONSOLA = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_ACTIVAR = """
$yo = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$accion = New-ScheduledTaskAction -Execute $env:JARVIS_PYTHONW -Argument '-m jarvis_ext.inicio' -WorkingDirectory $env:JARVIS_RAIZ
$cuando = New-ScheduledTaskTrigger -AtLogOn -User $yo
$cuando.Delay = 'PT30S'
$ajustes = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$quien = New-ScheduledTaskPrincipal -UserId $yo -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $env:JARVIS_TAREA -Action $accion -Trigger $cuando -Settings $ajustes -Principal $quien `
    -Description 'Servidor de JARVIS en segundo plano. Quitar: jarvisx inicio desactivar' -Force | Out-Null
"""
_QUITAR = "Unregister-ScheduledTask -TaskName $env:JARVIS_TAREA -Confirm:$false"
_ESTADO = ("$t = Get-ScheduledTask -TaskName $env:JARVIS_TAREA -ErrorAction SilentlyContinue; "
           "if ($t) { [string]$t.State } else { 'No' }")


class ErrorInicio(RuntimeError):
    """El mensaje es para el usuario."""


def _powershell(guion: str) -> str:
    from jarvis_ext import config

    entorno = {**os.environ, "JARVIS_TAREA": TAREA, "JARVIS_RAIZ": str(config.raiz()),
               "JARVIS_PYTHONW": str(Path(sys.executable).with_name("pythonw.exe"))}
    r = subprocess.run(["powershell", "-NoProfile", "-Command", "$ErrorActionPreference='Stop'\n" + guion], env=entorno,
                       capture_output=True, encoding="utf-8", errors="replace", creationflags=_SIN_CONSOLA, timeout=60)
    if r.returncode != 0:
        raise ErrorInicio(f"Windows no lo ha permitido: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def estado() -> str:
    """"No" si no está puesto; si no, el estado que da Windows (Ready, Running, Disabled)."""
    return _powershell(_ESTADO)


def activar() -> None:
    _powershell(_ACTIVAR)


def desactivar() -> None:
    if estado() != "No":
        _powershell(_QUITAR)


def _proceso_servidor(puerto: int = 8000) -> int | None:
    import psutil

    for c in psutil.net_connections(kind="tcp"):
        if c.status == psutil.CONN_LISTEN and c.laddr.port == puerto and c.pid:
            return c.pid
    return None


def parar() -> str:
    """Para el servidor de JARVIS, y solo si es el nuestro."""
    import psutil

    from jarvis_ext import app

    if app.estado_servidor() != "jarvis":
        return "JARVIS no está en marcha"
    pid = _proceso_servidor()
    if pid is None:
        raise ErrorInicio("No encuentro el proceso del servidor")
    p = psutil.Process(pid)
    if not any("jarvis" in x.casefold() for x in p.cmdline()):
        raise ErrorInicio(f"El proceso {pid} no parece de JARVIS: no lo toco")
    p.terminate()
    psutil.wait_procs([p], timeout=10)
    return "JARVIS parado"


def servir() -> None:
    """Lo que lanza la tarea: si ya hay un servidor, no hace nada."""
    from jarvis_ext import app

    if app.estado_servidor() != "parado":
        return
    proceso = app.arrancar_servidor()
    raise SystemExit(proceso.wait())


def main(argv: list[str]) -> None:
    try:
        if argv == ["activar"]:
            activar()
            print("Hecho: JARVIS arrancará en segundo plano al entrar en Windows. Se quita con `jarvisx inicio desactivar`.")
        elif argv == ["desactivar"]:
            desactivar()
            print("Hecho: JARVIS ya no arranca solo. Si está en marcha, sigue hasta `jarvisx inicio parar`.")
        elif argv == ["parar"]:
            print(parar())
        elif not argv:
            e = estado()
            print("no arranca con Windows" if e == "No" else f"arranca con Windows ({e})")
        else:
            raise SystemExit("uso: jarvisx inicio [activar | desactivar | parar]")
    except (ErrorInicio, subprocess.TimeoutExpired) as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    servir()
