"""Ver, abrir y cerrar aplicaciones de Windows."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from typing import Any

import psutil

from jarvis_ext.herramientas._base import ErrorHerramienta, Herramienta

# Cerrar esto deja Windows inservible, corta a JARVIS o estropea el entreno de FrankyCoach.
PROTEGIDOS = frozenset({
    "system", "registry", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "smss.exe",
    "svchost.exe", "dwm.exe", "explorer.exe", "fontdrvhost.exe", "msmpeng.exe", "securityhealthservice.exe",
    "python.exe", "pythonw.exe", "bun.exe", "node.exe", "jarvis.exe", "jarvisx.exe", "ollama.exe", "ollama app.exe",
    "powershell.exe", "pwsh.exe", "cmd.exe", "conhost.exe", "sshd.exe", "tailscaled.exe",
})

_cache: tuple[float, dict[str, str]] | None = None
_turno = threading.Lock()


def instaladas() -> dict[str, str]:
    """{nombre: AppID} de las aplicaciones del menú Inicio. Se recuerda 5 minutos."""
    global _cache
    with _turno:
        if _cache and time.monotonic() - _cache[0] < 300:
            return _cache[1]
        orden = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
                 "ConvertTo-Json -Compress @(Get-StartApps | Select-Object Name,AppID)")
        try:
            p = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", orden], capture_output=True,
                stdin=subprocess.DEVNULL, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            apps = {a["Name"]: a["AppID"] for a in json.loads(p.stdout.decode("utf-8", errors="replace"))}
        except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, KeyError) as exc:
            raise ErrorHerramienta(f"No se ha podido leer la lista de aplicaciones: {exc}") from exc
        _cache = (time.monotonic(), apps)
        return apps


class ListarAplicaciones(Herramienta):
    tool_id = "listar_aplicaciones"
    descripcion = "Lista las aplicaciones instaladas en el ordenador (las del menú Inicio)."
    parametros = {"filtro": {"type": "string", "description": "Solo las que contengan este texto."}}
    espera_s = 40.0

    def hacer(self, filtro: str = "") -> str:
        nombres = sorted((n for n in instaladas() if filtro.casefold() in n.casefold()), key=str.casefold)
        return "\n".join(nombres[:150]) or f"Ninguna aplicación contiene «{filtro}»."


class AbrirAplicacion(Herramienta):
    tool_id = "abrir_aplicacion"
    descripcion = "Abre una aplicación instalada. Usa el nombre exacto que da listar_aplicaciones."
    parametros = {"nombre": {"type": "string", "description": "Nombre exacto de la aplicación."}}
    obligatorios = ("nombre",)
    espera_s = 40.0

    def hacer(self, nombre: str) -> str:
        apps = instaladas()
        exacta = next((n for n in apps if n.casefold() == nombre.casefold()), None)
        if exacta is None:
            parecidas = [n for n in apps if nombre.casefold() in n.casefold()][:10]
            raise ErrorHerramienta(
                f"No hay ninguna aplicación llamada «{nombre}»."
                + (f" Parecidas: {', '.join(parecidas)}" if parecidas else ""))
        try:
            # El AppID sale del menú Inicio, no del modelo: no se puede colar una orden.
            os.startfile(f"shell:AppsFolder\\{apps[exacta]}")  # noqa: S606
        except OSError as exc:
            raise ErrorHerramienta(f"No se ha podido abrir {exacta}: {exc}") from exc
        return f"He pedido a Windows que abra {exacta}."


class CerrarAplicacion(Herramienta):
    tool_id = "cerrar_aplicacion"
    descripcion = (
        "Pide a una aplicación que se cierre, como al pulsar la X (puede preguntar si guardar). "
        "Usa el nombre del proceso que da listar_procesos, por ejemplo notepad.exe."
    )
    parametros = {"proceso": {"type": "string", "description": "Nombre del proceso, por ejemplo notepad.exe."}}
    obligatorios = ("proceso",)
    confirmar = True

    def hacer(self, proceso: str) -> str:
        nombre = proceso.casefold().strip()
        if not nombre.endswith(".exe"):
            nombre += ".exe"
        if nombre in PROTEGIDOS or nombre.removesuffix(".exe") in PROTEGIDOS:
            raise ErrorHerramienta(f"{nombre} está protegido: no se cierra desde JARVIS.")
        pids = {p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").casefold() == nombre}
        if not pids:
            raise ErrorHerramienta(f"{nombre} no está en ejecución.")
        if not cerrar_ventanas(pids):
            raise ErrorHerramienta(f"{nombre} no tiene ventanas abiertas que cerrar.")
        fin = time.monotonic() + 8
        while time.monotonic() < fin:
            if not any(psutil.pid_exists(p) for p in pids):
                return f"{nombre} se ha cerrado."
            time.sleep(0.3)
        return f"He pedido a {nombre} que se cierre, pero sigue abierto (quizá pregunta si guardar cambios)."


def cerrar_ventanas(pids: set[int]) -> int:
    """Manda WM_CLOSE a las ventanas visibles de esos procesos. Devuelve a cuántas.

    En las apps de la Tienda la ventana es de ApplicationFrameHost y la app solo tiene una hija
    dentro: se cierra el marco si alguna de sus hijas es del proceso pedido.
    """
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    prototipo = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [prototipo, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.EnumChildWindows.argtypes = [wintypes.HWND, prototipo, wintypes.LPARAM]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    ventanas: list[Any] = []

    def es_suya(hwnd: Any) -> bool:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value in pids

    def ver(hwnd: Any, _: Any) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        suya = es_suya(hwnd)
        clase = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, clase, 64)
        if not suya and clase.value == "ApplicationFrameWindow":
            hijas: list[Any] = []
            user32.EnumChildWindows(hwnd, prototipo(lambda h, _l: hijas.append(h) or True), 0)
            suya = any(es_suya(h) for h in hijas)
        if suya:
            ventanas.append(hwnd)
        return True

    user32.EnumWindows(prototipo(ver), 0)
    return sum(bool(user32.PostMessageW(h, 0x0010, 0, 0)) for h in ventanas)  # WM_CLOSE


HERRAMIENTAS = (ListarAplicaciones, AbrirAplicacion, CerrarAplicacion)
