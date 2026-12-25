"""La única salida del navegador de los agentes: un proxy de este PC que solo deja pasar hacia Internet.

Una página podría pedir cosas a tu router, a otros aparatos de casa, a Ollama o al propio JARVIS. Mirar la dirección antes de abrirla
no basta: su nombre puede apuntar a un sitio al mirarlo y a otro al abrirlo. Aquí se busca el nombre una sola vez, se comprueba que
todas sus direcciones son de Internet y se conecta justo a una de ellas.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import socket
import threading
from collections.abc import Callable
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

PUERTOS = frozenset({80, 443, 8080, 8443})
_CABECERA, _TROZO = 64 * 1024, 64 * 1024
_CONECTAR_S, _PARADA_S = 10.0, 120.0


def es_de_internet(ip: str) -> bool:
    """Ni este PC, ni tu red, ni Tailscale, ni direcciones reservadas."""
    from openjarvis.security.ssrf import is_private_ip

    try:
        return ipaddress.ip_address(ip.split("%")[0]).is_global and not is_private_ip(ip)
    except ValueError:
        return False


class NoSePuede(Exception):
    """Esa dirección no es de Internet o no contesta."""


class Filtro:
    """Escucha en un puerto libre de este PC. `vale` solo se cambia en las pruebas."""

    def __init__(self, vale: Callable[[str], bool] = es_de_internet, puertos: frozenset[int] | None = PUERTOS) -> None:
        self._vale, self._puertos = vale, puertos
        self._bucle = asyncio.new_event_loop()
        self._bucle.set_exception_handler(lambda _, c: log.debug("agentes: %s", c.get("message")))  # conexiones que cortan de golpe
        threading.Thread(target=self._bucle.run_forever, name="jarvis-filtro", daemon=True).start()
        self._servidor = asyncio.run_coroutine_threadsafe(asyncio.start_server(self._atender, "127.0.0.1", 0, limit=_CABECERA), self._bucle).result(10)
        self.direccion = f"http://127.0.0.1:{self._servidor.sockets[0].getsockname()[1]}"

    def cerrar(self) -> None:
        async def todo() -> None:
            self._servidor.close()
            for t in asyncio.all_tasks() - {asyncio.current_task()}:
                t.cancel()

        with contextlib.suppress(Exception):
            asyncio.run_coroutine_threadsafe(todo(), self._bucle).result(5)
        self._bucle.call_soon_threadsafe(self._bucle.stop)

    async def _atender(self, lee: asyncio.StreamReader, escribe: asyncio.StreamWriter) -> None:
        try:
            cabecera = await asyncio.wait_for(lee.readuntil(b"\r\n\r\n"), _PARADA_S)
            metodo, destino, version = cabecera.split(b"\r\n", 1)[0].decode("latin-1").split(" ", 2)
            tunel = metodo == "CONNECT"
            partes = urlsplit(f"//{destino}" if tunel else destino)
            if not partes.hostname or not (tunel or partes.scheme == "http"):
                raise NoSePuede("petición rara")
            lejos_lee, lejos_escribe = await self._conectar(partes.hostname, partes.port or (443 if tunel else 80))
        except (NoSePuede, ValueError) as exc:
            log.info("agentes: no se deja pasar: %s", exc)
            await _responder(escribe, "403 Forbidden")
            return
        except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            await _responder(escribe, "502 Bad Gateway")
            return
        if tunel:
            escribe.write(b"HTTP/1.1 200 OK\r\n\r\n")
        else:  # una petición por conexión: la siguiente podría ir a otro sitio
            camino = (partes.path or "/") + (f"?{partes.query}" if partes.query else "")
            resto = [x for x in cabecera.split(b"\r\n")[1:-2] if not x.lower().startswith((b"proxy-", b"connection:"))]
            lejos_escribe.write(b"\r\n".join([f"{metodo} {camino} {version}".encode("latin-1"), *resto, b"Connection: close", b"", b""]))
        await asyncio.gather(_pasar(lee, lejos_escribe), _pasar(lejos_lee, escribe))

    async def _conectar(self, nombre: str, puerto: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        if self._puertos is not None and puerto not in self._puertos:
            raise NoSePuede(f"el puerto {puerto} no es de una web")
        hallado = await asyncio.wait_for(self._bucle.getaddrinfo(nombre, puerto, type=socket.SOCK_STREAM), _CONECTAR_S)
        ips = list(dict.fromkeys(str(x[4][0]) for x in hallado))
        if not ips or not all(self._vale(ip) for ip in ips):
            raise NoSePuede(f"{nombre} no está en Internet")
        for ip in ips[:4]:
            with contextlib.suppress(OSError, TimeoutError):
                return await asyncio.wait_for(asyncio.open_connection(ip, puerto), _CONECTAR_S / 2)
        raise OSError("no contesta")


async def _responder(escribe: asyncio.StreamWriter, que: str) -> None:
    with contextlib.suppress(OSError):
        escribe.write(f"HTTP/1.1 {que}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
        await escribe.drain()
        escribe.close()


async def _pasar(de: asyncio.StreamReader, a: asyncio.StreamWriter) -> None:
    with contextlib.suppress(OSError, TimeoutError):
        while trozo := await asyncio.wait_for(de.read(_TROZO), _PARADA_S):
            a.write(trozo)
            await a.drain()
    with contextlib.suppress(OSError, RuntimeError):
        a.close()
