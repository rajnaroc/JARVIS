"""Gemini: qué sale del ordenador, la clave y los errores. Google se sustituye por un servidor de mentira."""

from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path

import httpx
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from jarvis_ext import config as jconfig
from jarvis_ext import nube

CLAVE = "clave-de-prueba-123"
MODELO = "gemini-3.8-flash"
PIDE = {"model": f"nube/{MODELO}", "messages": [{"role": "user", "content": "hola"}], "stream": True, "temperature": 0.7}


def sse(*trozos: dict) -> bytes:
    return b"".join(b"data: " + json.dumps(t).encode() + b"\n\n" for t in trozos) + b"data: [DONE]\n\n"


def trozo(texto: str | None = None, final: str | None = None, **mas) -> dict:
    return {"choices": [{"index": 0, "delta": {"content": texto} if texto else {}, "finish_reason": final}], **mas}


class Google:
    def __init__(self) -> None:
        self.peticiones: list[httpx.Request] = []
        self.respuesta = httpx.Response(200, content=sse(trozo("Ho"), trozo("la"), trozo(final="stop"),
                                                         {"choices": [], "usage": {"total_tokens": 7}}))

    def __call__(self, peticion: httpx.Request) -> httpx.Response:
        self.peticiones.append(peticion)
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
        return self.respuesta


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> Google:
    g = Google()
    monkeypatch.setattr(nube, "_cliente", lambda: httpx.AsyncClient(transport=httpx.MockTransport(g)))
    monkeypatch.setattr(nube, "leer_clave", lambda: CLAVE)
    return g


def app(tmp_path: Path, **cfg) -> TestClient:
    c = jconfig.NubeConfig(**{"activa": True, **cfg})
    r, a = APIRouter(prefix="/v1/jarvis"), FastAPI()
    nube.anadir_rutas(r, c, nube.Contador(tmp_path / "nube.json", c.max_dia))
    a.include_router(r)
    return TestClient(a)


def eventos(texto: str) -> list[dict]:
    return [json.loads(x[6:]) for x in texto.splitlines() if x.startswith("data: ") and x != "data: [DONE]"]


def test_conversacion(google, tmp_path):
    c = app(tmp_path)
    ev = eventos(c.post("/v1/jarvis/nube/chat", json=PIDE).text)
    assert "".join(e["choices"][0]["delta"].get("content", "") for e in ev) == "Hola"
    assert [e["choices"][0]["finish_reason"] for e in ev] == [None, None, "stop"]
    assert ev[-1]["usage"] == {"total_tokens": 7}  # en el último: la web deja de leer ahí
    assert c.get("/v1/jarvis/nube").json()["hoy"] == 1


def test_solo_sale_la_conversacion(google, tmp_path):
    app(tmp_path).post("/v1/jarvis/nube/chat", json={**PIDE, "tools": [{"x": 1}], "user": "Aaron"})
    p, = google.peticiones
    assert p.url.host == "generativelanguage.googleapis.com" and p.url.scheme == "https"
    assert CLAVE not in str(p.url) and p.headers["authorization"] == f"Bearer {CLAVE}"
    d = json.loads(p.content)
    assert set(d) == {"model", "messages", "max_tokens", "stream", "stream_options"}
    assert d["model"] == MODELO and d["messages"][1:] == PIDE["messages"]
    assert "no tienes herramientas" in d["messages"][0]["content"]
    assert "por voz" not in d["messages"][0]["content"]
    app(tmp_path).post("/v1/jarvis/nube/chat", json={**PIDE, "voz": True})
    assert "por voz" in json.loads(google.peticiones[1].content)["messages"][0]["content"]


@pytest.mark.parametrize("rol", ["system", "tool"])
def test_resultados_de_herramientas_no_pasan(google, tmp_path, rol):
    r = app(tmp_path).post("/v1/jarvis/nube/chat", json={**PIDE, "messages": [{"role": rol, "content": "x"}]})
    assert r.status_code == 422 and not google.peticiones


@pytest.mark.parametrize(("cfg", "modelo", "codigo"), [
    ({"activa": False}, MODELO, 403), ({}, "gemini-4-carbon", 400), ({"max_dia": 0}, MODELO, 502)])
def test_no_llega_a_google(google, tmp_path, cfg, modelo, codigo):
    r = app(tmp_path, **cfg).post("/v1/jarvis/nube/chat", json={**PIDE, "model": f"nube/{modelo}"})
    assert r.status_code == codigo and not google.peticiones


def test_sin_clave(google, tmp_path, monkeypatch):
    monkeypatch.setattr(nube, "leer_clave", lambda: None)
    c = app(tmp_path)
    assert c.get("/v1/jarvis/nube").json()["modelos"] == []
    assert c.post("/v1/jarvis/nube/chat", json=PIDE).status_code == 409 and not google.peticiones


@pytest.mark.parametrize(("codigo", "cuerpo", "dice"), [
    (429, "quota", "cupo"), (400, '{"message": "API key not valid"}', "no acepta la clave"), (401, "", "no acepta la clave"),
    (404, "", "ya no ofrece"), (503, "", "saturado")])
def test_errores_claros_sin_repetir_a_google(google, tmp_path, caplog, codigo, cuerpo, dice):
    caplog.set_level(logging.DEBUG)
    google.respuesta = httpx.Response(codigo, text=cuerpo + f" {CLAVE}")
    r = app(tmp_path).post("/v1/jarvis/nube/chat", json=PIDE)
    assert r.status_code == 502 and dice in r.json()["detail"]
    assert CLAVE not in r.text and CLAVE not in caplog.text


def test_sin_internet(google, tmp_path):
    google.respuesta = httpx.ConnectError("x")
    assert "internet" in app(tmp_path).post("/v1/jarvis/nube/chat", json=PIDE).json()["detail"]


def test_google_no_contesta(google, tmp_path):
    google.respuesta = httpx.ReadTimeout("x")
    assert "saturado" in app(tmp_path).post("/v1/jarvis/nube/chat", json=PIDE).json()["detail"]


@pytest.mark.parametrize(("final", "dice"), [("length", "límite de longitud"), ("content_filter", "filtro"), (None, "cortado")])
def test_respuesta_incompleta_lo_dice(google, tmp_path, final, dice):
    google.respuesta = httpx.Response(200, content=sse(trozo("Ho"), *([trozo(final=final)] if final else [])))
    r = app(tmp_path).post("/v1/jarvis/nube/chat", json=PIDE)
    assert dice in r.text and eventos(r.text)[-1]["choices"][0]["finish_reason"] == "stop"


def test_limite_diario(tmp_path):
    c = nube.Contador(tmp_path / "n.json", 2)
    c.sumar(), c.sumar()
    with pytest.raises(nube.ErrorNube, match="límite de 2"):
        c.sumar()
    (tmp_path / "n.json").write_text('{"dia": "2020-01-01", "peticiones": 2}')
    assert c.hoy() == 0
    (tmp_path / "n.json").write_text("roto")
    assert c.hoy() == 0


def test_clave_en_windows():
    nombre = f"JARVIS/prueba-{uuid.uuid4()}"
    try:
        assert nube.leer_clave(nombre) is None
        nube.guardar_clave("áB-1", nombre)
        assert nube.leer_clave(nombre) == "áB-1"
    finally:
        assert nube.borrar_clave(nombre)
    assert nube.leer_clave(nombre) is None and not nube.borrar_clave(nombre)


def test_consola_comprueba_antes_de_guardar(monkeypatch, capsys):
    guardadas = []
    monkeypatch.setattr(nube.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(nube.getpass, "getpass", lambda _: f" {CLAVE} ")
    monkeypatch.setattr(nube, "guardar_clave", guardadas.append)

    def mala(_):
        raise nube.ErrorNube("no vale")
    monkeypatch.setattr(nube, "modelos_de", mala)
    with pytest.raises(SystemExit, match="No se ha guardado"):
        nube.main(jconfig.NubeConfig(), ["clave"])
    assert not guardadas
    monkeypatch.setattr(nube, "modelos_de", lambda _: {MODELO})
    nube.main(jconfig.NubeConfig(), ["clave"])
    assert guardadas == [CLAVE] and CLAVE not in capsys.readouterr().out
    with pytest.raises(SystemExit, match="uso"):  # la clave no se admite como argumento: quedaría en el historial
        nube.main(jconfig.NubeConfig(), ["clave", CLAVE])


def test_el_bloqueo_de_otras_nubes_sigue_puesto():
    assert jconfig.cargar().permisos.nube is False
