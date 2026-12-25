"""La ventana de escritorio (`jarvisx app`), sin abrir Edge ni el servidor de verdad."""

from __future__ import annotations

import http.server
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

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
    monkeypatch.setattr(app, "arrancar_servidor", lambda: hecho.append("arranca") or SimpleNamespace(poll=lambda: None))
    monkeypatch.setattr(app, "esperar_servidor", lambda p: hecho.append("espera"))
    monkeypatch.setattr(app, "esperar_cierre", lambda p: hecho.append("cierre"))
    monkeypatch.setattr(app, "pendientes", lambda: 0)
    monkeypatch.setattr(app, "voz_en_marcha", lambda: False)
    monkeypatch.setattr(app, "parar", lambda p: hecho.append("para"))
    monkeypatch.setattr(freellmapi, "abrir_programa", lambda cfg: hecho.append("freellmapi"))
    monkeypatch.setattr(app.subprocess, "run", lambda *a, **k: hecho.append("ventana"))
    return hecho


def test_arranca_y_para_lo_suyo(falso, monkeypatch) -> None:
    monkeypatch.setattr(app, "estado_servidor", lambda: "parado")
    app.abrir()
    assert falso == ["freellmapi", "arranca", "espera", "ventana", "cierre", "para"]


@pytest.mark.parametrize(("esperan", "voz", "vueltas"), [
    ([2, 1, 0], [False] * 3, 3),  # hasta que sale el último recordatorio
    ([0, 0, 0], [True, True, False], 3),  # «Jarvis» escuchando con la ventana cerrada
    ([None, None, 0], [False] * 3, 3),  # ocupado un momento: no se para por eso
    ([None] * 10, [False] * 10, 6),  # colgado: sí
])
def test_sigue_mientras_haga_falta(falso, monkeypatch, esperan, voz, vueltas) -> None:
    from jarvis_ext import avisos

    esperan, voz, avisado = iter(esperan), iter(voz), []
    monkeypatch.setattr(app, "estado_servidor", lambda: "parado")
    monkeypatch.setattr(app, "pendientes", lambda: next(esperan))
    monkeypatch.setattr(app, "voz_en_marcha", lambda: next(voz))
    monkeypatch.setattr(app.time, "sleep", lambda _s: None)
    monkeypatch.setattr(avisos, "en_segundo_plano", lambda *a: avisado.append(a[1]))
    app.abrir()
    assert falso == ["freellmapi", "arranca", "espera", "ventana", *["cierre"] * vueltas, "para"]
    assert len(avisado) <= 1  # lo dice una vez


def test_cuenta_lo_que_espera(sitio) -> None:
    url, respuesta = sitio
    respuesta["cuerpo"] = b'{"recordatorios": [{}, {}], "tareas": [{"proxima": 5.0}, {"proxima": null}]}'
    assert app.pendientes(url) == 3
    respuesta["cuerpo"] = b'{"recordatorios": [], "tareas": [], "programando": true}'
    assert app.pendientes(url) == 1  # cerrar la ventana no corta lo que está programando
    respuesta["codigo"] = 500
    assert app.pendientes(url) is None
    assert app.pendientes("http://127.0.0.1:9") is None


def test_sabe_si_alguien_escucha(monkeypatch) -> None:
    import ctypes

    monkeypatch.setattr(app, "MUTEX_VOZ", "Local\\JARVIS-voz-prueba")
    assert not app.voz_en_marcha()
    k = ctypes.WinDLL("kernel32")
    k.CreateMutexW.restype, k.CloseHandle.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    h = k.CreateMutexW(None, False, app.MUTEX_VOZ)
    assert app.voz_en_marcha()
    k.CloseHandle(h)
    assert not app.voz_en_marcha()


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
