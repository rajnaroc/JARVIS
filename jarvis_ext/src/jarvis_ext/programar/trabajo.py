"""Programas que se cierran con JARVIS. Ni un servidor de pruebas ni un navegador invisible se quedan abiertos."""

from __future__ import annotations

import ctypes
import subprocess
from ctypes import wintypes
from typing import Any

_MATAR_AL_CERRAR, _CON_PRIORIDAD, _LIMITES = 0x2000, 0x20, 9
_CONSULTAR = 0x1000  # solo saber de él, sin poder tocarlo
_POR_DEBAJO = 0x4000  # menos prioridad que tus programas: programar no debe notarse en un juego ni en el entreno


class _Basicos(ctypes.Structure):
    _fields_ = [("tiempo_proceso", ctypes.c_int64), ("tiempo_total", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                ("minimo", ctypes.c_size_t), ("maximo", ctypes.c_size_t), ("procesos", wintypes.DWORD),
                ("afinidad", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("reparto", wintypes.DWORD)]


class _Extendidos(ctypes.Structure):
    _fields_ = [("basicos", _Basicos), ("es", ctypes.c_uint64 * 6), ("memoria_proceso", ctypes.c_size_t),
                ("memoria_total", ctypes.c_size_t), ("pico_proceso", ctypes.c_size_t), ("pico_total", ctypes.c_size_t)]


def _kernel() -> Any:
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.argtypes, k.CreateJobObjectW.restype = [ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k.OpenProcess.argtypes, k.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE
    k.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    return k


class Trabajo:
    """Grupo de procesos de Windows («job»). Al cerrarlo, o al morir JARVIS, Windows cierra todo lo que haya dentro."""

    def __init__(self) -> None:
        self._k = _kernel()
        self._h = self._k.CreateJobObjectW(None, None)
        if not self._h:
            raise ctypes.WinError(ctypes.get_last_error())
        limites = _Extendidos()
        limites.basicos.LimitFlags = _MATAR_AL_CERRAR | _CON_PRIORIDAD
        limites.basicos.PriorityClass = _POR_DEBAJO
        if not self._k.SetInformationJobObject(self._h, _LIMITES, ctypes.byref(limites), ctypes.sizeof(limites)):
            fallo = ctypes.WinError(ctypes.get_last_error())
            self.cerrar()
            raise fallo

    def lanzar(self, orden: list[str], **opciones: Any) -> subprocess.Popen[bytes]:
        p = subprocess.Popen(orden, creationflags=subprocess.CREATE_NO_WINDOW, **opciones)
        if not self._k.AssignProcessToJobObject(self._h, int(p._handle)):  # type: ignore[attr-defined]  # noqa: SLF001
            fallo = ctypes.WinError(ctypes.get_last_error())
            p.kill()
            raise fallo
        return p

    def tiene(self, pid: int) -> bool:
        """Si ese programa se ha lanzado aquí, o lo ha lanzado uno que se lanzó aquí."""
        proceso = self._k.OpenProcess(_CONSULTAR, False, pid) if self._h else None
        if not proceso:
            return False
        try:
            esta = wintypes.BOOL()
            return bool(self._k.IsProcessInJob(proceso, self._h, ctypes.byref(esta)) and esta.value)
        finally:
            self._k.CloseHandle(proceso)

    def cerrar(self) -> None:
        h, self._h = self._h, None
        if h:
            self._k.TerminateJobObject(h, 1)
            self._k.CloseHandle(h)
