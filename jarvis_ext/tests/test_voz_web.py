"""Escucha continua de la ventana: cuándo una frase va con JARVIS, y el WebSocket entero con un micrófono falso."""

from __future__ import annotations

import types
from pathlib import Path

import numpy as np
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from jarvis_ext import pausa, remoto, voz, voz_web
from jarvis_ext.config import JarvisConfig, VozConfig

VOZ, NADA = np.full(voz.BLOQUE, 9000, np.int16), np.zeros(voz.BLOQUE, np.int16)
SEG = 1000 / voz.MS_BLOQUE  # bloques por segundo


def detector(bloque: np.ndarray) -> float:
    return 1.0 if bloque[0] else 0.0


class Mesa:
    """Oyente con el reloj atado al audio."""

    def __init__(self, **cfg) -> None:
        self.t = 100.0
        self.o = voz_web.Oyente(VozConfig(**cfg), detector, lambda: self.t)
        self.avisos: list = []
        self.frases: list[bool] = []

    def meter(self, bloque: np.ndarray, s: float) -> None:
        for _ in range(round(s * SEG)):
            self.t += voz.MS_BLOQUE / 1000
            avisos, frase = self.o.oir(bloque)
            self.avisos += avisos
            if frase:
                self.frases.append(frase[1])

    def decir(self, s: float = 1.0) -> None:
        self.meter(VOZ, s)
        self.meter(NADA, 1.0)


def test_dormido_y_atento():
    m = Mesa()
    m.decir()
    assert m.frases == [False] and not m.avisos
    m.o.cambiar("libre", True)
    m.decir()
    assert m.frases == [False, True] and m.avisos == [{"tipo": "atento", "activo": True}]
    m.meter(NADA, 13)
    m.decir()
    assert m.frases[-1] is False and m.avisos[-1] == {"tipo": "atento", "activo": False}


def test_empezar_a_tiempo_vale_aunque_acabe_tarde():
    m = Mesa()
    m.o.cambiar("libre", True)
    m.meter(NADA, 11)
    m.decir(3)
    assert m.frases == [True]


def test_mientras_piensa_hace_falta_el_nombre():
    m = Mesa()
    m.o.cambiar("ocupado", False)
    m.decir()
    assert m.frases == [False]


def test_interrumpir():
    m = Mesa()
    m.o.cambiar("hablando", False)
    m.meter(VOZ, 0.2)
    m.meter(NADA, 1)
    assert not m.avisos  # una tos no lo calla
    m.decir(1)
    assert m.avisos[0] == {"tipo": "interrumpe"} and m.avisos.count({"tipo": "interrumpe"}) == 1 and m.frases[-1] is True


def test_sin_interrupciones_no_se_oye_a_si_mismo():
    m = Mesa(interrumpir=False)
    m.o.cambiar("hablando", False)
    m.decir(2)
    m.meter(VOZ, 1)
    m.o.cambiar("libre", True)  # acaba de hablar con el final de su voz aún en el micrófono
    m.meter(VOZ, 0.15)
    m.meter(NADA, 1)
    assert not m.frases and m.avisos == [{"tipo": "atento", "activo": True}]
    m.decir()
    assert m.frases == [True]


@pytest.mark.parametrize(("texto", "abierta", "sale"), [
    ("Jarvis, ¿qué hora es?", False, ("orden", "¿qué hora es?")), ("¿Qué hora es?", False, None),
    ("¿Y en Londres?", True, ("orden", "¿Y en Londres?")), ("Jarvis.", False, ("llamada", "")),
    ("Eso es todo.", True, ("despedida", "Eso es todo.")), ("Jarvis, para", False, ("despedida", "para")),
    ("para", False, None), ("", True, None)])
def test_interpretar(texto, abierta, sale):
    d = voz_web.interpretar(texto, abierta)
    assert (d and (d["accion"], d["texto"])) == sale


@pytest.fixture
def conexion(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr(voz_web.atender, "__defaults__", (lambda: detector, 0.0))
    cfg = JarvisConfig()
    cfg.pausa.franky_datos, cfg.pausa.tarea = str(tmp_path), ""
    guardia = pausa.Guardia(cfg)
    oido: list[bytes] = []
    motor = types.SimpleNamespace(health=lambda: True, supports_hotwords=True, texto="Jarvis, ¿qué hora es?")

    def transcribir(audio, *, format, language, hotwords):
        oido.append(audio)
        if isinstance(motor.texto, Exception):
            raise motor.texto
        return types.SimpleNamespace(text=motor.texto)
    motor.transcribe = transcribir
    app, r = FastAPI(), APIRouter(prefix="/v1/jarvis")
    voz_web.anadir_rutas(r, VozConfig(), guardia)
    app.include_router(r)
    app.state.speech_backend = motor
    app.add_middleware(remoto.Puerta, dispositivos=remoto.Dispositivos(tmp_path / "d.db"), nombres=frozenset)
    c = TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 5))
    return types.SimpleNamespace(c=c, motor=motor, oido=oido, guardia=guardia)


def hablar(ws, s: float = 1.0) -> None:
    for _ in range(round(s * SEG)):
        ws.send_bytes(VOZ.tobytes())
    ws.send_bytes(np.tile(NADA, 16).tobytes())
    ws.send_bytes(np.tile(NADA, 16).tobytes())


def test_de_punta_a_punta(conexion):
    with conexion.c.websocket_connect("ws://127.0.0.1:8000/v1/jarvis/voz") as ws:
        assert ws.receive_json() == {"tipo": "listo"}
        hablar(ws)
        assert ws.receive_json() == {"tipo": "frase", "accion": "orden", "texto": "¿qué hora es?"}
        assert conexion.oido[0][:4] == b"RIFF"


def test_lo_que_no_va_con_el_no_sale_ni_se_anota(conexion, caplog):
    caplog.set_level("DEBUG")
    with conexion.c.websocket_connect("ws://127.0.0.1:8000/v1/jarvis/voz") as ws:
        ws.receive_json()
        conexion.motor.texto = "la clave del banco es 1234"
        hablar(ws)
        while not conexion.oido:
            ws.send_bytes(NADA.tobytes())
        conexion.motor.texto = RuntimeError("x")
        hablar(ws)
        assert ws.receive_json()["tipo"] == "error"  # lo siguiente que llega: la anterior no salió
    assert "1234" not in caplog.text


def test_en_pausa_no_transcribe(conexion, monkeypatch):
    monkeypatch.setattr(conexion.guardia, "ultimo", lambda: types.SimpleNamespace(pausada=True, motivo="entrena"))
    with conexion.c.websocket_connect("ws://127.0.0.1:8000/v1/jarvis/voz") as ws:
        ws.receive_json()
        hablar(ws)
        assert ws.receive_json() == {"tipo": "pausa", "motivo": "entrena"}
    assert not conexion.oido


@pytest.mark.parametrize("malo", [b"123", b"\0" * voz_web.BYTES_BLOQUE * 17])
def test_mensajes_raros_cierran(conexion, malo):
    with conexion.c.websocket_connect("ws://127.0.0.1:8000/v1/jarvis/voz") as ws:
        ws.receive_json()
        ws.send_bytes(malo)
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_otra_pagina_no_puede_abrir_el_microfono(conexion):
    with pytest.raises(WebSocketDisconnect):
        with conexion.c.websocket_connect("ws://127.0.0.1:8000/v1/jarvis/voz", headers={"origin": "https://malo.example"}):
            pass


def test_sin_reconocimiento_lo_dice(conexion):
    conexion.motor.health = lambda: False
    with conexion.c.websocket_connect("ws://127.0.0.1:8000/v1/jarvis/voz") as ws:
        assert ws.receive_json()["tipo"] == "error"


def test_lo_que_no_suena_a_jarvis_ni_se_transcribe(conexion, monkeypatch):
    suena = [voz_web.oido.Nombre.NO, voz_web.oido.Nombre.QUIZA]
    monkeypatch.setattr(voz_web.oido, "filtro", lambda _m: lambda _a: suena.pop(0))
    with conexion.c.websocket_connect("ws://127.0.0.1:8000/v1/jarvis/voz") as ws:
        ws.receive_json()
        hablar(ws)
        hablar(ws)
        assert ws.receive_json()["accion"] == "orden" and len(conexion.oido) == 1 and not suena
        ws.send_json({"estado": "libre", "atento": True})  # conversación abierta: no hace falta el nombre, ni el filtro
        assert ws.receive_json() == {"tipo": "atento", "activo": True} if hablar(ws) is None else False
        assert ws.receive_json()["accion"] == "orden" and len(conexion.oido) == 2


def test_la_ventana_manda_sobre_el_icono(conexion):
    """Con las dos escuchando contestaría dos veces."""
    with conexion.c.websocket_connect("ws://127.0.0.1:8000/v1/jarvis/voz?fondo=1") as icono:
        assert icono.receive_json() == {"tipo": "listo"}
        with conexion.c.websocket_connect("ws://127.0.0.1:8000/v1/jarvis/voz") as ventana:
            assert ventana.receive_json() == {"tipo": "listo"}
            hablar(icono)
            assert icono.receive_json() == {"tipo": "pausa", "motivo": "te escucho en la ventana"}
            hablar(ventana)
            assert ventana.receive_json()["accion"] == "orden"
        hablar(icono)
        assert icono.receive_json() == {"tipo": "pausa", "motivo": ""}
        hablar(icono)
        assert icono.receive_json()["accion"] == "orden" and len(conexion.oido) in (2, 3)
