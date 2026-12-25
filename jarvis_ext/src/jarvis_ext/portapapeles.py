"""Coge el texto seleccionado en el programa que tienes delante, sin perder lo que tuvieras copiado.

No hay otra forma que valga en todos los programas: se pulsa «copiar» por ti, se lee el portapapeles y se deja como estaba.
Se pulsa Ctrl+Insert y no Ctrl+C, que en una terminal sin nada seleccionado pararía el programa que esté en marcha.
"""

from __future__ import annotations

import contextlib
import ctypes
import functools
import time
from collections.abc import Iterator
from ctypes import wintypes

VK_SHIFT, VK_CONTROL, VK_ALT, VK_INSERT, VK_WIN, VK_WIN_D = 0x10, 0x11, 0x12, 0x2D, 0x5B, 0x5C
SOLTAR, EXTENDIDA = 0x2, 0x1
CF_DIB, CF_UNICODETEXT, CF_HDROP = 8, 13, 15
MAX_BYTES = 128 * 1024 * 1024  # por formato: una captura 4K ocupa 33 MB


class _Tecla(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("que", wintypes.DWORD), ("cuando", wintypes.DWORD),
                ("extra", ctypes.c_size_t)]


class _Raton(ctypes.Structure):  # no se usa: da a la unión el tamaño que espera Windows
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG), ("dato", wintypes.DWORD), ("que", wintypes.DWORD),
                ("cuando", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class _Union(ctypes.Union):
    _fields_ = [("tecla", _Tecla), ("raton", _Raton)]


class _Entrada(ctypes.Structure):
    _fields_ = [("tipo", wintypes.DWORD), ("u", _Union)]


@functools.cache
def _api() -> tuple[ctypes.WinDLL, ctypes.WinDLL]:
    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    u.OpenClipboard.argtypes = [wintypes.HWND]
    u.EnumClipboardFormats.argtypes = [wintypes.UINT]
    u.GetClipboardData.argtypes, u.GetClipboardData.restype = [wintypes.UINT], wintypes.HANDLE
    u.SetClipboardData.argtypes, u.SetClipboardData.restype = [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE
    u.RegisterClipboardFormatW.argtypes, u.RegisterClipboardFormatW.restype = [wintypes.LPCWSTR], wintypes.UINT
    u.GetClipboardSequenceNumber.restype = wintypes.DWORD
    u.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Entrada), ctypes.c_int]
    u.GetAsyncKeyState.argtypes, u.GetAsyncKeyState.restype = [ctypes.c_int], ctypes.c_short
    k.GlobalAlloc.argtypes, k.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL
    k.GlobalSize.argtypes, k.GlobalSize.restype = [wintypes.HGLOBAL], ctypes.c_size_t
    k.GlobalLock.argtypes, k.GlobalLock.restype = [wintypes.HGLOBAL], wintypes.LPVOID
    k.GlobalUnlock.argtypes = k.GlobalFree.argtypes = [wintypes.HGLOBAL]
    return u, k


@functools.cache
def _formatos() -> tuple[int, ...]:
    """Lo que se guarda y se devuelve: texto, imágenes, archivos y texto con formato. Windows saca de ahí los demás."""
    u, _ = _api()
    return (CF_UNICODETEXT, CF_DIB, CF_HDROP, *(u.RegisterClipboardFormatW(n) for n in
                                                ("HTML Format", "Rich Text Format", "PNG", "Preferred DropEffect")))


@contextlib.contextmanager
def _abierto(hwnd: int) -> Iterator[None]:
    u, _ = _api()
    for _intento in range(25):  # otro programa puede tenerlo abierto un momento
        if u.OpenClipboard(hwnd):
            break
        time.sleep(0.02)
    else:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        u.CloseClipboard()


def _leer(formato: int) -> bytes | None:
    u, k = _api()
    h = u.GetClipboardData(formato)
    tamano = k.GlobalSize(h) if h else 0
    if not 0 < tamano <= MAX_BYTES or not (puntero := k.GlobalLock(h)):
        return None
    try:
        return ctypes.string_at(puntero, tamano)
    finally:
        k.GlobalUnlock(h)


def guardar(hwnd: int) -> dict[int, bytes]:
    with _abierto(hwnd):
        return {f: datos for f in _formatos() if (datos := _leer(f)) is not None}


def restaurar(hwnd: int, datos: dict[int, bytes]) -> None:
    u, k = _api()
    # Que el historial del portapapeles (Win+V) no apunte otra vez lo que ya tenía.
    fuera = u.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
    with _abierto(hwnd):
        u.EmptyClipboard()
        for formato, contenido in {**datos, **({fuera: b"\0"} if datos else {})}.items():
            h = k.GlobalAlloc(0x2, len(contenido))  # GMEM_MOVEABLE
            if not h:
                continue
            ctypes.memmove(k.GlobalLock(h), contenido, len(contenido))
            k.GlobalUnlock(h)
            if not u.SetClipboardData(formato, h):  # si sale bien, el trozo ya es de Windows
                k.GlobalFree(h)


def leer_texto(hwnd: int) -> str:
    with _abierto(hwnd):
        return (_leer(CF_UNICODETEXT) or b"").decode("utf-16-le", "replace").partition("\0")[0]


def _pulsar(*teclas: tuple[int, int]) -> None:
    entradas = (_Entrada * len(teclas))(*(_Entrada(1, _Union(tecla=_Tecla(vk, 0, que, 0, 0))) for vk, que in teclas))
    _api()[0].SendInput(len(teclas), entradas, ctypes.sizeof(_Entrada))


def _esperar_a_que_sueltes(espera_s: float = 1.0) -> None:
    """Con Ctrl y Alt aún apretadas, «copiar» sería otro atajo."""
    u, _ = _api()
    limite, mandos = time.monotonic() + espera_s, (VK_SHIFT, VK_CONTROL, VK_ALT, VK_WIN, VK_WIN_D)
    while apretadas := [vk for vk in mandos if u.GetAsyncKeyState(vk) & 0x8000]:
        if time.monotonic() > limite:
            _pulsar(*((vk, SOLTAR) for vk in apretadas))
            return
        time.sleep(0.02)


def copiar_seleccion(hwnd: int, espera_s: float = 0.8) -> str:
    """El texto seleccionado en el programa de delante; "" si no hay o no deja copiarlo. `hwnd`: una ventana de este hilo."""
    u, _ = _api()
    _esperar_a_que_sueltes()
    antes = guardar(hwnd)
    numero = u.GetClipboardSequenceNumber()
    _pulsar((VK_CONTROL, 0), (VK_INSERT, EXTENDIDA), (VK_INSERT, EXTENDIDA | SOLTAR), (VK_CONTROL, SOLTAR))
    limite = time.monotonic() + espera_s
    while u.GetClipboardSequenceNumber() == numero:
        if time.monotonic() > limite:
            return ""  # nadie ha copiado nada: el portapapeles está como estaba
        time.sleep(0.02)
    time.sleep(0.08)  # hay programas que lo escriben en varias veces
    try:
        return leer_texto(hwnd)
    finally:
        restaurar(hwnd, antes)
