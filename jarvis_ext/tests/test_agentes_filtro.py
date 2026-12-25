"""Agentes: la salida del navegador. Con conexiones de verdad entre programas de este PC."""

from __future__ import annotations

import http.server
import socket
import threading

import httpx
import pytest

from jarvis_ext.agentes import filtro


class Casa(http.server.BaseHTTPRequestHandler):
    """Un programa de este PC, como Ollama o el propio JARVIS."""

    protocol_version = "HTTP/1.1"
    visto: list[tuple[str, str]] = []

    def do_GET(self) -> None:  # noqa: N802
        self.visto.append((self.path, self.headers.get("Connection", "")))
        self.send_response(200)
        self.send_header("Content-Length", "5")
        self.end_headers()
        self.wfile.write(b"dentr")

    def log_message(self, *_: object) -> None: ...


@pytest.fixture
def casa():
    Casa.visto = []
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Casa)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address[1]
    s.shutdown()


@pytest.fixture
def abrir():
    abiertos = []

    def _abrir(*args, **k):
        abiertos.append(filtro.Filtro(*args, **k))
        return abiertos[-1]

    yield _abrir
    for f in abiertos:
        f.cerrar()


def pide(f: filtro.Filtro, url: str) -> httpx.Response:
    with httpx.Client(proxy=f.direccion, trust_env=False, timeout=5) as c:
        return c.get(url)


@pytest.mark.parametrize("nombre", ["127.0.0.1", "localhost", "[::1]", "0.0.0.0", "2130706433", "127.1"])
def test_nada_de_este_pc(casa, abrir, nombre):
    f = abrir(puertos=None)
    try:
        assert pide(f, f"http://{nombre}:{casa}/api").status_code in (403, 502)
    except httpx.HTTPError:
        pass
    assert Casa.visto == []


@pytest.mark.parametrize("ip", ["192.168.1.1", "10.0.0.2", "172.16.3.4", "169.254.1.1", "100.101.102.103", "::1", "fd00::1", "fe80::1%3",
                                "::ffff:192.168.1.1", "224.0.0.1", "0.0.0.0", "no es una ip"])
def test_tu_red_no_es_internet(ip):
    assert not filtro.es_de_internet(ip)


def test_lo_de_internet_vale():
    assert filtro.es_de_internet("8.8.8.8") and filtro.es_de_internet("2a00:1450:4003:80f::200e")


def test_un_nombre_de_internet_que_apunta_a_tu_red(casa, abrir, monkeypatch):
    """El nombre parece de fuera, pero su dirección es de dentro."""
    f = abrir(puertos=None)

    async def engano(nombre, puerto, **_):
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", puerto)), (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", puerto))]

    monkeypatch.setattr(f._bucle, "getaddrinfo", engano)
    assert pide(f, f"http://inocente.example:{casa}/").status_code == 403 and Casa.visto == []


def test_solo_puertos_de_web(abrir):
    f = abrir(vale=lambda _: True)
    with socket.create_connection(("127.0.0.1", int(f.direccion.rsplit(":", 1)[1])), timeout=5) as s:
        s.sendall(b"CONNECT 127.0.0.1:25 HTTP/1.1\r\n\r\n")
        assert b"403" in s.recv(200)


def test_deja_pasar_lo_que_vale(casa, abrir):
    f = abrir(vale=lambda _: True, puertos=None)
    r = pide(f, f"http://127.0.0.1:{casa}/hola?a=1")
    assert r.text == "dentr" and Casa.visto == [("/hola?a=1", "close")]


def test_el_tunel_de_las_paginas_seguras(casa, abrir):
    f = abrir(vale=lambda _: True, puertos=None)
    with socket.create_connection(("127.0.0.1", int(f.direccion.rsplit(":", 1)[1])), timeout=5) as s:
        s.sendall(f"CONNECT 127.0.0.1:{casa} HTTP/1.1\r\n\r\n".encode())
        assert b"200" in s.recv(200)
        s.sendall(b"GET /por-el-tunel HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        leido = b""
        while t := s.recv(1000):
            leido += t
    assert leido.endswith(b"dentr") and Casa.visto[0][0] == "/por-el-tunel"


@pytest.mark.parametrize("basura", [b"\r\n\r\n", b"GET\r\n\r\n", b"GET /sin-destino HTTP/1.1\r\n\r\n", b"CONNECT :0 HTTP/1.1\r\n\r\n", b"GET ftp://x/ HTTP/1.1\r\n\r\n",
                                    b"\x16\x03\x01\r\n\r\n"])
def test_aguanta_cualquier_cosa(abrir, basura):
    f = abrir()
    with socket.create_connection(("127.0.0.1", int(f.direccion.rsplit(":", 1)[1])), timeout=5) as s:
        s.sendall(basura)
        assert s.recv(100).startswith(b"HTTP/1.1 4") or not s.recv(100)
