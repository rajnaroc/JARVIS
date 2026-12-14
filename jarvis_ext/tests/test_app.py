"""La ventana de escritorio (`jarvisx app`), sin abrir Edge ni el servidor de verdad."""

from __future__ import annotations

import http.server
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from jarvis_ext import app, freellmapi


@pytest.fixture
def sitio():
    """Servidor local que contesta lo que se le diga."""
    respuesta = {"codigo": 200, "cuerpo": b"{}"}

    class Manejador(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(respuesta["codigo"])
            self.end_headers()
            self.wfile.write(respuesta["cuerpo"])

        def log_message(self, *_: object) -> None: ...

    s = http.server.HTTPServer(("127.0.0.1", 0), Manejador)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}", respuesta
    s.shutdown()
    s.server_close()


@pytest.mark.parametrize(("codigo", "cuerpo", "esperado"), [
    (200, b'{"pausa": {}}', "jarvis"), (200, b"{}", "otro"), (200, b"<html>", "otro"), (404, b"", "otro")])
def test_reconoce_el_servidor(sitio, codigo, cuerpo, esperado) -> None:
    url, respuesta = sitio
    respuesta.update(codigo=codigo, cuerpo=cuerpo)
    assert app.estado_servidor(url) == esperado


def test_sin_servidor() -> None:
    assert app.estado_servidor("http://127.0.0.1:9") == "parado"


@pytest.fixture
def falso(monkeypatch, tmp_path):
    hecho: list[str] = []
    monkeypatch.setattr(app, "buscar_edge", lambda: Path("edge.exe"))
    monkeypatch.setattr(app, "carpeta", lambda: tmp_path)
    monkeypatch.setattr(app, "arrancar_servidor", lambda: hecho.append("arranca") or object())
    monkeypatch.setattr(app, "esperar_servidor", lambda p: hecho.append("espera"))
    monkeypatch.setattr(app, "esperar_cierre", lambda p: hecho.append("cierre"))
    monkeypatch.setattr(app, "parar", lambda p: hecho.append("para"))
    monkeypatch.setattr(freellmapi, "abrir_programa", lambda cfg: hecho.append("freellmapi"))
    monkeypatch.setattr(app.subprocess, "run", lambda *a, **k: hecho.append("ventana"))
    return hecho


def test_arranca_y_para_lo_suyo(falso, monkeypatch) -> None:
    monkeypatch.setattr(app, "estado_servidor", lambda: "parado")
    app.abrir()
    assert falso == ["freellmapi", "arranca", "espera", "ventana", "cierre", "para"]


def test_no_para_un_servidor_que_ya_estaba(falso, monkeypatch) -> None:
    monkeypatch.setattr(app, "estado_servidor", lambda: "jarvis")
    app.abrir()
    assert falso == ["freellmapi", "ventana"]


def test_no_abre_un_servidor_sin_permisos(falso, monkeypatch) -> None:
    monkeypatch.setattr(app, "estado_servidor", lambda: "otro")
    with pytest.raises(app.ErrorApp, match="puerto 8000"):
        app.abrir()
    assert falso == []


def test_si_no_arranca_lo_para_y_no_abre(falso, monkeypatch) -> None:
    monkeypatch.setattr(app, "estado_servidor", lambda: "parado")

    def falla(_: object) -> None:
        raise app.ErrorApp("no arranca")

    monkeypatch.setattr(app, "esperar_servidor", falla)
    with pytest.raises(app.ErrorApp):
        app.abrir()
    assert falso == ["freellmapi", "arranca", "para"]


def test_parar_acaba_con_el_proceso() -> None:
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    app.parar(p)
    assert p.wait(timeout=10) is not None
    app.parar(p)  # ya no existe: no falla


def test_espera_aunque_edge_se_relance(tmp_path) -> None:
    """El proceso lanzado ya acabó, pero otro Edge con el mismo perfil sigue abierto."""
    candado = tmp_path / "lockfile"
    threading.Timer(0.3, candado.touch).start()
    threading.Timer(1.5, candado.unlink).start()
    inicio = time.monotonic()
    app.esperar_cierre(tmp_path, margen_s=1.0)
    assert time.monotonic() - inicio >= 2.0
