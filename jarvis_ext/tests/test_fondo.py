"""«Jarvis» con la ventana cerrada, de punta a punta: servidor y WebSocket de verdad; micrófono, altavoz y modelos, falsos."""

from __future__ import annotations

import io
import json
import socket
import threading
import time
import types
from collections.abc import Callable

import numpy as np
import pytest
import uvicorn
from fastapi import APIRouter, Body, FastAPI, HTTPException
from fastapi.responses import Response, StreamingResponse

from jarvis_ext import app, fondo, pausa, voz, voz_web
from jarvis_ext.config import JarvisConfig, VozConfig

SI, NO = np.full(voz.BLOQUE, 9000, np.int16), np.zeros(voz.BLOQUE, np.int16)


def esperar(que: Callable[[], object], s: float = 8) -> None:
    limite = time.monotonic() + s
    while not que():
        assert time.monotonic() < limite, "no ha pasado"
        time.sleep(0.01)


def sse(*trozos: str) -> StreamingResponse:
    return StreamingResponse((f"data: {json.dumps({'choices': [{'delta': {'content': t}}]})}\n\n" for t in trozos),
                             media_type="text/event-stream")


@pytest.fixture
def e(tmp_path, monkeypatch):
    """`e.decir(texto)` es alguien hablando; `e.dicho`, lo que JARVIS dice en alto; `e.estados`, lo que ve el icono."""
    e = types.SimpleNamespace(oira=[], dicho=[], estados=[], local=[], nube=[], voz_nube=None, falla_nube=False, abiertos=0,
                              cola=[], cerrar=threading.Event(), conexiones=[], paradas=[])
    monkeypatch.setattr(voz_web.atender, "__defaults__", (lambda: lambda b: float(b[0] > 0), 0.0))
    monkeypatch.setattr(voz_web.oido, "filtro", lambda _m: lambda _a: voz_web.oido.Nombre.QUIZA)
    monkeypatch.setattr(fondo, "contar", lambda estado, texto="": e.estados.append((estado, texto)))
    monkeypatch.setattr(fondo, "_modelo", lambda: "local")
    cfg = JarvisConfig()
    cfg.pausa.franky_datos, cfg.pausa.tarea = str(tmp_path), ""
    api, r = FastAPI(), APIRouter(prefix="/v1/jarvis")
    voz_web.anadir_rutas(r, VozConfig(), pausa.Guardia(cfg))
    api.include_router(r)
    api.state.speech_backend = types.SimpleNamespace(
        health=lambda: True, transcribe=lambda *_a, **_k: types.SimpleNamespace(text=e.oira.pop(0)))

    @api.get("/v1/speech/health")
    @api.get("/v1/speech/tts/health")
    def salud() -> dict:
        return {"available": True}

    @api.post("/v1/speech/synthesize")
    def sintetizar(text: str = Body(embed=True)) -> Response:
        e.dicho.append(text)
        return Response(voz.a_wav(np.zeros(1600, np.int16)))

    @api.get("/v1/approvals/pending")
    def pendientes() -> dict:
        return {"actions": []}

    @api.post("/v1/jarvis/orden")
    def orden(texto: str = Body(embed=True)) -> dict:
        return {"respuesta": "Música en pausa." if "pausa" in texto else None}

    @api.get("/v1/jarvis/freellmapi")
    def libre() -> dict:
        return {"voz": e.voz_nube}

    @api.post("/v1/jarvis/freellmapi/chat")
    def nube(cuerpo: dict = Body()):
        e.nube.append(cuerpo)
        if e.falla_nube:
            raise HTTPException(502, "sin cupo")
        return sse("Desde la ", "nube.")

    @api.post("/v1/chat/completions")
    def local(cuerpo: dict = Body()):
        e.local.append([m["content"] for m in cuerpo["messages"] if m["role"] != "system"])
        return sse("Desde ", "aquí.")

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
    servidor = uvicorn.Server(uvicorn.Config(api, host="127.0.0.1", port=puerto, log_level="error"))
    threading.Thread(target=servidor.run, daemon=True).start()
    esperar(lambda: servidor.started)
    e.cfg = VozConfig(servidor=f"http://127.0.0.1:{puerto}")

    def micro(parar):
        e.abiertos += 1
        e.paradas.append(parar)
        try:
            while not parar():
                yield e.cola.pop(0) if e.cola else NO
                time.sleep(0.001)
        finally:
            e.abiertos -= 1

    def decir(texto: str) -> None:
        e.oira.append(texto)
        e.cola.extend([SI] * 20 + [NO] * 30)  # con un silencio detrás: si no, serían la misma frase

    def conectar():
        ws = voz.conectar(e.cfg.servidor, fondo=True)
        e.conexiones.append(ws)
        return ws

    altavoz = types.SimpleNamespace(decir=lambda _a, _hz, seguir: seguir())
    e.decir = decir
    e.hilo = threading.Thread(target=fondo.atender, args=(e.cfg, e.cerrar, lambda: None), daemon=True,
                              kwargs={"conectar": conectar, "altavoz": altavoz, "micro": micro, "reintento_s": 0.05})
    e.empezar = lambda: (e.hilo.start(), esperar(lambda: e.estados))
    yield e
    e.cerrar.set()
    if e.hilo.ident:
        e.hilo.join(5)
    servidor.should_exit = True


def test_contesta_con_la_ventana_cerrada_y_al_apagarlo_suelta_el_micro(e) -> None:
    e.empezar()
    assert e.estados == [("escuchando", "")] and e.abiertos == 1
    e.decir("qué buena tarde hace")
    e.decir("Jarvis, pausa la música")
    esperar(lambda: e.dicho)
    assert e.dicho == ["Música en pausa."] and not e.local  # lo que no iba con él no llega a ningún sitio
    e.decir("Jarvis, cuéntame algo")
    esperar(lambda: len(e.dicho) == 2)
    e.decir("¿y qué más?")
    esperar(lambda: len(e.local) == 2)
    assert e.local[1] == ["pausa la música", "Música en pausa.", "cuéntame algo", "Desde aquí.", "¿y qué más?"]
    e.cerrar.set()
    e.hilo.join(5)
    assert not e.hilo.is_alive() and e.abiertos == 0


def test_a_la_nube_solo_va_lo_que_contesto_ella(e) -> None:
    e.voz_nube, e.falla_nube = "nube/voz", True
    e.empezar()
    assert e.estados[0] == ("escuchando", "nube/voz")
    e.decir("Jarvis, lee mi archivo secreto")
    esperar(lambda: e.dicho == ["Desde aquí."])  # la nube falla: contesta el de aquí
    e.falla_nube = False
    e.decir("Jarvis, capital de Francia")
    esperar(lambda: e.dicho[-1] == "Desde la nube.")
    e.decir("¿y de Italia?")
    esperar(lambda: len(e.nube) == 3)
    assert [m["content"] for m in e.nube[1]["messages"]] == ["capital de Francia"]
    assert [m["content"] for m in e.nube[2]["messages"]] == ["capital de Francia", "Desde la nube.", "¿y de Italia?"]
    assert all(c["voz"] is True and c["model"] == "nube/voz" for c in e.nube)


def test_si_se_corta_se_vuelve_a_conectar(e) -> None:
    e.empezar()
    e.conexiones[0].close()
    esperar(lambda: e.estados.count(("escuchando", "")) == 2)
    e.decir("Jarvis, pausa")
    esperar(lambda: e.dicho == ["Música en pausa."])
    esperar(lambda: e.abiertos == 1)  # no se queda con dos micrófonos
    vieja, nueva = e.paradas
    assert vieja() and not nueva()  # tampoco si el primero se había atascado y tarda en mirar si tiene que cerrarse


def test_calla_mientras_escucha_la_ventana(e) -> None:
    e.empezar()
    with voz.conectar(e.cfg.servidor) as ventana:
        assert json.loads(ventana.recv()) == {"tipo": "listo"}
        esperar(lambda: e.estados[-1] == ("pausa", "te escucho en la ventana"))
    esperar(lambda: e.estados[-1] == ("escuchando", ""))


# --- el proceso ---------------------------------------------------------------

def test_se_cierra_con_quien_lo_lanzo(monkeypatch, capsys) -> None:
    soltar, visto = threading.Event(), []
    monkeypatch.setattr(fondo.sys, "stdin", types.SimpleNamespace(read=lambda: soltar.wait(5)))
    monkeypatch.setattr(fondo, "atender", lambda _c, cerrar, _a: visto.append(app.voz_en_marcha()) or soltar.set() or cerrar.wait(5))
    assert not app.voz_en_marcha()
    assert fondo.main(VozConfig()) == 0 and visto == [True] and not app.voz_en_marcha()
    assert json.loads(capsys.readouterr().out)["estado"] == "preparando"


def test_dos_a_la_vez_no_y_los_fallos_se_cuentan(monkeypatch, capsys) -> None:
    monkeypatch.setattr(fondo.sys, "stdin", io.StringIO(""))
    with fondo._turno():
        assert fondo.main(VozConfig()) == 1
    assert "Ya hay otro" in capsys.readouterr().out

    def falla(*_a) -> None:
        raise SystemExit("No puedo usar el micrófono: no hay")

    monkeypatch.setattr(fondo, "atender", falla)
    assert fondo.main(VozConfig()) == 1
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == {"estado": "error", "texto": "No puedo usar el micrófono: no hay"}


def test_el_servidor_que_arranca_lo_cuida_y_lo_para(monkeypatch) -> None:
    pasos: list[str] = []
    proceso = types.SimpleNamespace(poll=lambda: None)
    monkeypatch.setattr(fondo.sys, "stdin", io.StringIO(""))
    monkeypatch.setattr("jarvis_ext.freellmapi.abrir_programa", lambda _c: pasos.append("freellmapi"))
    monkeypatch.setattr(app, "estado_servidor", lambda: "parado")
    monkeypatch.setattr(app, "arrancar_servidor", lambda: pasos.append("arranca") or proceso)
    monkeypatch.setattr(app, "esperar_servidor", lambda _p: None)
    monkeypatch.setattr(app, "cuidar", lambda _p, _r: pasos.append(f"cuida, voz={app.voz_en_marcha()}"))
    monkeypatch.setattr(app, "parar", lambda _p: pasos.append("para"))
    monkeypatch.setattr(fondo, "atender", lambda _c, _x, asegurar: asegurar())
    assert fondo.main(VozConfig()) == 0
    assert pasos == ["freellmapi", "arranca", "cuida, voz=False", "para"]
