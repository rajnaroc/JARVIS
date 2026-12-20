"""FreeLLMAPI: qué sale, a quién, y el bloqueo si contesta quien no debe. El programa se sustituye por uno de mentira."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from jarvis_ext import config as jconfig
from jarvis_ext import freellmapi as fl
from jarvis_ext import nube

CLAVE = "freellmapi-de-prueba"
PIDE = {"model": fl.MODELO, "messages": [{"role": "user", "content": "hola"}], "max_tokens": 1000}
CHAT = "/v1/jarvis/freellmapi/chat"
CUERPO = (b'data: {"choices":[{"delta":{"content":"Hola"},"finish_reason":null}]}\n\n'
          b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')


class Programa:
    def __init__(self) -> None:
        self.peticiones: list[httpx.Request] = []
        self.codigo, self.cabeceras = 200, {"x-routed-via": "groq/llama-3.3"}
        self.fallo: Exception | None = None

    def __call__(self, p: httpx.Request) -> httpx.Response:
        self.peticiones.append(p)
        if self.fallo:
            raise self.fallo
        return httpx.Response(self.codigo, headers=self.cabeceras, content=CUERPO)


@pytest.fixture
def programa(monkeypatch: pytest.MonkeyPatch) -> Programa:
    p = Programa()
    monkeypatch.setattr(fl, "_cliente", lambda: httpx.AsyncClient(transport=httpx.MockTransport(p)))
    monkeypatch.setattr(fl, "leer_clave", lambda nombre: CLAVE if nombre == fl.CREDENCIAL else None)
    return p


def app(tmp_path: Path, **cfg) -> TestClient:
    c = jconfig.FreeLLMAPIConfig(**{"activa": True, **cfg})
    r, a = APIRouter(prefix="/v1/jarvis"), FastAPI()
    fl.anadir_rutas(r, c, nube.Contador(tmp_path / "f.json", c.max_dia), fl.Bloqueo(tmp_path / "b.json"))
    a.include_router(r)
    return TestClient(a)


def test_contesta_y_dice_quien(programa, tmp_path):
    r = app(tmp_path).post(CHAT, json=PIDE)
    assert r.status_code == 200 and "Hola" in r.text and "FreeLLMAPI: groq/llama-3.3" in r.text


def test_solo_sale_la_conversacion_y_solo_con_su_perfil(programa, tmp_path):
    app(tmp_path).post(CHAT, json={**PIDE, "tools": [{"x": 1}], "user": "Aaron"})
    p, = programa.peticiones
    assert str(p.url) == "http://127.0.0.1:31415/v1/chat/completions" and p.headers["authorization"] == f"Bearer {CLAVE}"
    d = json.loads(p.content)
    assert set(d) == {"model", "messages", "max_tokens", "stream", "stream_options"}
    assert d["model"] == "auto:jarvis" and d["messages"][1:] == PIDE["messages"] and d["max_tokens"] == 1000


@pytest.mark.parametrize("papel", ["system", "tool"])
def test_ni_system_ni_tool(programa, tmp_path, papel):
    r = app(tmp_path).post(CHAT, json={**PIDE, "messages": [{"role": papel, "content": "x"}]})
    assert r.status_code == 422 and not programa.peticiones


@pytest.mark.parametrize(("codigo", "cabeceras", "dice"), [
    (200, {"x-routed-via": "kilo/algo"}, "kilo"),
    (200, {"x-routed-via": "groq/a", "x-fallback-trail": "aihorde/b key1=timeout; google/c key2=x"}, "aihorde"),
    (503, {"x-fallback-trail": "kilo/b key1=timeout"}, "kilo"),
    (200, {}, "desconocido"),
])
def test_empresa_no_permitida_bloquea(programa, tmp_path, codigo, cabeceras, dice):
    programa.codigo, programa.cabeceras = codigo, cabeceras
    c = app(tmp_path)
    r = c.post(CHAT, json=PIDE)
    assert r.status_code == 502 and dice in r.json()["detail"] and "Hola" not in r.text
    programa.codigo, programa.cabeceras = 200, {"x-routed-via": "groq/a"}
    c = app(tmp_path)  # sigue tras reiniciar
    assert c.post(CHAT, json=PIDE).status_code == 409 and len(programa.peticiones) == 1
    assert dice in c.get("/v1/jarvis/freellmapi").json()["bloqueo"]
    fl.Bloqueo(tmp_path / "b.json").quitar()
    assert c.post(CHAT, json=PIDE).status_code == 200


def test_bloqueo_ilegible_sigue_bloqueando(programa, tmp_path):
    (tmp_path / "b.json").write_text("{roto", encoding="utf-8")
    assert app(tmp_path).post(CHAT, json=PIDE).status_code == 409 and not programa.peticiones


@pytest.mark.parametrize("via", ["cache", "idempotency"])
def test_respuesta_repetida_no_bloquea(programa, tmp_path, via):
    programa.cabeceras = {"x-routed-via": via}
    assert app(tmp_path).post(CHAT, json=PIDE).status_code == 200


@pytest.mark.parametrize(("codigo", "dice"), [(400, "perfil"), (401, "clave"), (429, "cupo"), (503, "cupo"), (500, "500")])
def test_errores_en_claro(programa, tmp_path, codigo, dice):
    programa.codigo, programa.cabeceras = codigo, {}
    r = app(tmp_path).post(CHAT, json=PIDE)
    assert r.status_code == 502 and dice in r.json()["detail"]
    assert app(tmp_path).get("/v1/jarvis/freellmapi").json()["bloqueo"] is None


@pytest.mark.parametrize(("fallo", "dice"), [(httpx.ConnectError("x"), "no está abierto"), (httpx.ReadTimeout("x"), "60 s")])
def test_sin_programa(programa, tmp_path, fallo, dice):
    programa.fallo = fallo
    assert dice in app(tmp_path).post(CHAT, json=PIDE).json()["detail"]


def test_apagado_sin_clave_y_tope(programa, tmp_path, monkeypatch):
    assert app(tmp_path, activa=False).post(CHAT, json=PIDE).status_code == 403
    assert app(tmp_path).post(CHAT, json={**PIDE, "model": "nube/otro"}).status_code == 400
    c = app(tmp_path, max_dia=1)
    c.post(CHAT, json=PIDE)
    assert "límite de 1" in c.post(CHAT, json=PIDE).json()["detail"] and len(programa.peticiones) == 1
    monkeypatch.setattr(fl, "leer_clave", lambda nombre: None)
    assert c.post(CHAT, json=PIDE).status_code == 409
    assert c.get("/v1/jarvis/freellmapi").json()["lista"] is False


def test_por_defecto_apagado():
    assert jconfig.FreeLLMAPIConfig().activa is False


def test_todas_las_empresas(programa, tmp_path):
    programa.cabeceras = {"x-routed-via": "kilo/algo"}
    (tmp_path / "b.json").write_text('["kilo"]', encoding="utf-8")  # un bloqueo de antes ya no cuenta
    c = app(tmp_path, proveedores=["*"])
    r = c.post(CHAT, json=PIDE)
    assert r.status_code == 200 and "FreeLLMAPI: kilo/algo" in r.text
    c.post(CHAT, json={**PIDE, "model": f"{fl.MODELO}/meta/llama-3.3"})
    assert [json.loads(p.content)["model"] for p in programa.peticiones] == ["auto", "meta/llama-3.3"]
    programa.codigo = 400
    assert "ese modelo" in c.post(CHAT, json=PIDE).json()["detail"]


def test_con_lista_no_se_eligen_modelos_sueltos(programa, tmp_path):
    for modelo in (f"{fl.MODELO}/llama", f"{fl.MODELO}/auto"):
        assert app(tmp_path).post(CHAT, json={**PIDE, "model": modelo}).status_code == 400
    assert app(tmp_path, proveedores=["*"]).post(CHAT, json={**PIDE, "model": f"{fl.MODELO}/"}).status_code == 400
    assert not programa.peticiones


def test_lista_de_modelos(programa, tmp_path, monkeypatch):
    listo = {"available": True, "execution_status": "ready"}
    monkeypatch.setattr(fl, "catalogo", lambda clave, espera: [
        {"id": "auto", "available": True}, {"id": "claude-sonnet-4-5", "available": True}, {"id": "llama", **listo},
        {"id": "sin-clave", "available": False, "execution_status": "needsKey"}, {"id": "llama", **listo}])
    e = app(tmp_path, proveedores=["*"]).get("/v1/jarvis/freellmapi").json()
    assert e["modelos"] == ["nube/freellmapi", "nube/freellmapi/llama"] and e["aviso"] is None
    assert app(tmp_path).get("/v1/jarvis/freellmapi").json()["modelos"] == ["nube/freellmapi"]

    def cerrado(clave, espera):
        raise nube.ErrorNube("no está abierto")
    monkeypatch.setattr(fl, "catalogo", cerrado)
    e = app(tmp_path, proveedores=["*"]).get("/v1/jarvis/freellmapi").json()
    assert e["lista"] and "abierto" in e["aviso"]


@pytest.mark.parametrize(("cfg", "clave", "abierto", "abre"), [
    ({}, "k", False, True), ({}, "k", True, False), ({}, None, False, False),
    ({"activa": False}, "k", False, False), ({"abrir_con_jarvis": False}, "k", False, False)])
def test_abre_el_programa_solo_si_hace_falta(monkeypatch, cfg, clave, abierto, abre):
    abiertos: list[str] = []
    monkeypatch.setattr(fl, "leer_clave", lambda nombre: clave)
    monkeypatch.setattr(fl, "en_marcha", lambda: abierto)
    monkeypatch.setattr(fl.os, "startfile", abiertos.append)
    c = jconfig.FreeLLMAPIConfig(**{"activa": True, "abrir_con_jarvis": True, **cfg})
    assert fl.abrir_programa(c) is abre and abiertos == ([fl.PROGRAMA] if abre else [])


def test_sin_instalar_no_impide_abrir_jarvis(monkeypatch):
    def falla(_: str) -> None:
        raise OSError("no existe")
    monkeypatch.setattr(fl, "leer_clave", lambda nombre: "k")
    monkeypatch.setattr(fl, "en_marcha", lambda: False)
    monkeypatch.setattr(fl.os, "startfile", falla)
    assert fl.abrir_programa(jconfig.FreeLLMAPIConfig(activa=True, abrir_con_jarvis=True)) is False


class Cupos(Programa):
    """Contesta solo los modelos que no se han quedado sin cupo."""

    def __init__(self, agotados: set[str]) -> None:
        super().__init__()
        self.agotados = agotados

    def __call__(self, p: httpx.Request) -> httpx.Response:
        self.peticiones.append(p)
        if json.loads(p.content)["model"] in self.agotados:
            return httpx.Response(429)
        return httpx.Response(200, headers={"x-routed-via": "groq/x"}, content=CUERPO)


@pytest.mark.parametrize(("agotados", "pedidos", "codigo"), [
    (set(), ["gpt-oss-120b"], 200),
    ({"gpt-oss-120b"}, ["gpt-oss-120b", "gpt-oss-20b"], 200),
    ({"gpt-oss-120b", "gpt-oss-20b"}, ["gpt-oss-120b", "gpt-oss-20b"], 502),
])
def test_voz_prueba_los_modelos_por_orden(monkeypatch, tmp_path, agotados, pedidos, codigo):
    p = Cupos(agotados)
    monkeypatch.setattr(fl, "_cliente", lambda: httpx.AsyncClient(transport=httpx.MockTransport(p)))
    monkeypatch.setattr(fl, "leer_clave", lambda nombre: CLAVE)
    c = app(tmp_path, proveedores=["*"], voz=["gpt-oss-120b", "gpt-oss-20b"])
    r = c.post(CHAT, json={**PIDE, "model": fl.VOZ, "voz": True})
    assert r.status_code == codigo and [json.loads(x.content)["model"] for x in p.peticiones] == pedidos
    assert codigo == 200 or "cupo" in r.json()["detail"]
    assert all(nube.POR_VOZ in json.loads(x.content)["messages"][0]["content"] for x in p.peticiones)
    assert c.get("/v1/jarvis/freellmapi").json()["hoy"] == 1  # una pregunta, aunque se intente con dos modelos


def test_voz_solo_si_esta_configurada(programa, tmp_path):
    pide = {**PIDE, "model": fl.VOZ}
    assert app(tmp_path, proveedores=["*"]).post(CHAT, json=pide).status_code == 400
    assert app(tmp_path, voz=["gpt-oss-120b"]).post(CHAT, json=pide).status_code == 400  # con lista de empresas, no
    assert not programa.peticiones
    assert app(tmp_path, proveedores=["*"]).get("/v1/jarvis/freellmapi").json()["voz"] is None
    assert app(tmp_path, proveedores=["*"], voz=["a"]).get("/v1/jarvis/freellmapi").json()["voz"] == fl.VOZ


def test_voz_con_el_programa_cerrado_no_insiste(programa, tmp_path):
    programa.fallo = httpx.ConnectError("x")
    r = app(tmp_path, proveedores=["*"], voz=["a", "b"]).post(CHAT, json={**PIDE, "model": fl.VOZ})
    assert r.status_code == 502 and "no está abierto" in r.json()["detail"] and len(programa.peticiones) == 1
