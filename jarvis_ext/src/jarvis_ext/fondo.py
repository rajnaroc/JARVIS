"""«Jarvis» con la ventana cerrada: `jarvisx voz --fondo`. Lo lanza el icono de la bandeja (bandeja.py) si se lo pides.

El micrófono está abierto solo mientras viva quien lo ha lanzado: al cerrarse su entrada (porque lo apagas, o porque el icono
desaparece) se cierra. Lo que oye no se guarda ni se anota. Si el servidor no está en marcha, lo arranca, y lo cuida hasta que
nadie lo necesite.

Cuenta cómo está en su salida, un JSON por línea: {"estado": "preparando" | "escuchando" | "pausa" | "permiso" | "error",
"texto": ...}.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import logging
import sys
import threading
from collections.abc import Callable, Iterator
from typing import Any

from websockets.exceptions import WebSocketException

from jarvis_ext import app, voz
from jarvis_ext.config import VozConfig

log = logging.getLogger("jarvis_ext.fondo")

ERROR_ALREADY_EXISTS = 183


def contar(estado: str, texto: str = "") -> None:
    with contextlib.suppress(OSError, ValueError):  # quien lo lanzó ya no lee
        print(json.dumps({"estado": estado, "texto": texto}), flush=True)


@contextlib.contextmanager
def _turno() -> Iterator[bool]:
    """False si ya hay otro escuchando. Mientras dura, app.cuidar sabe que el servidor hace falta."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.CreateMutexW(None, False, app.MUTEX_VOZ)
    libre = ctypes.get_last_error() != ERROR_ALREADY_EXISTS
    try:
        yield libre
    finally:
        k.CloseHandle(h)


def _modelo() -> str:
    from openjarvis.core.config import load_config

    return str(load_config().intelligence.default_model)


def atender(cfg: VozConfig, cerrar: threading.Event, asegurar: Callable[[], None], *,
            conectar: Callable[[], Any] | None = None, altavoz: voz.Altavoz | None = None,
            micro: Callable[[Callable[[], bool]], Iterator[Any]] | None = None, reintento_s: float = 3.0) -> None:
    """Escucha hasta que se ponga `cerrar`. Si se corta la conexión, vuelve a llamar a `asegurar` y a conectarse."""
    servidor = voz.Servidor(cfg.servidor)
    conv = voz.Conversacion(servidor, altavoz or voz.AltavozReal(cfg.altavoz), _modelo(), mostrar=lambda _: None, tono=True,
                            al_pedir_permiso=lambda: contar("permiso"))
    conectar = conectar or (lambda: voz.conectar(cfg.servidor, fondo=True))
    micro = micro or (lambda parar: voz.microfono(cfg.microfono, parar))
    while not cerrar.is_set():
        asegurar()
        if cerrar.is_set():
            return
        servidor.comprobar()
        with contextlib.suppress(OSError, WebSocketException), conectar() as ws:
            sigue = threading.Event()  # de esta conexión: el micrófono no se queda abierto si se corta
            try:
                voz.escuchar(conv, micro(lambda sigue=sigue: cerrar.is_set() or sigue.is_set()), ws,
                             lambda motivo: contar("pausa" if motivo else "escuchando", motivo or (servidor.nube() or "")))
            finally:
                sigue.set()
        if not cerrar.wait(reintento_s):
            contar("preparando")


def main(cfg: VozConfig) -> int:
    from jarvis_ext import config, freellmapi

    cerrar = threading.Event()

    def vigilar() -> None:
        with contextlib.suppress(OSError, ValueError):
            sys.stdin.read()  # vuelve cuando quien lo lanzó cierra su lado
        cerrar.set()

    threading.Thread(target=vigilar, name="jarvis-entrada", daemon=True).start()
    servidor = None

    def asegurar() -> None:
        nonlocal servidor
        estado = app.estado_servidor()
        if estado == "otro":
            raise app.ErrorApp("El puerto 8000 lo está usando otro programa.")
        if estado == "parado":
            if servidor is not None and servidor.poll() is None:
                app.parar(servidor)
            freellmapi.abrir_programa(config.cargar().freellmapi)
            servidor = app.arrancar_servidor()
            app.esperar_servidor(servidor)

    codigo = 0
    try:
        with _turno() as libre:
            if not libre:
                contar("error", "Ya hay otro JARVIS escuchando.")
                return 1
            contar("preparando")
            try:
                atender(cfg, cerrar, asegurar)
            except (app.ErrorApp, SystemExit) as exc:
                contar("error", str(exc))
                codigo = 1
            except Exception as exc:  # noqa: BLE001 - se cuenta en vez de desaparecer sin más
                log.exception("la escucha ha fallado")
                contar("error", f"La escucha ha fallado ({type(exc).__name__}).")
                codigo = 1
        if servidor is not None:  # ya sin el micrófono: puede que la ventana o un recordatorio lo necesiten
            app.cuidar(servidor, app.carpeta() / "ventana")
    finally:
        if servidor is not None:
            app.parar(servidor)
    return codigo
