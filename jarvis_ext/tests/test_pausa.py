"""Tests de la pausa de JARVIS por FrankyCoach."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import httpx
import psutil
import pytest

from jarvis_ext import config as jconfig
from jarvis_ext import pausa


@pytest.fixture
def cfg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> jconfig.JarvisConfig:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    c = jconfig.JarvisConfig()
    c.pausa.franky_datos = str(tmp_path / "datos-motor")
    (tmp_path / "datos-motor").mkdir()
    c.pausa.tarea = ""
    return c


def escribir_en_marcha(cfg: jconfig.JarvisConfig, pid: int) -> None:
    (Path(cfg.pausa.franky_datos) / "en-marcha.json").write_text(
        json.dumps({"tipo": "noche", "pid": pid}), encoding="utf8"
    )


def test_sin_franky_activo(cfg):
    assert not pausa.Guardia(cfg).estado().pausada


def test_franky_vivo_pausa(cfg):
    escribir_en_marcha(cfg, os.getpid())
    e = pausa.Guardia(cfg).estado()
    assert e.pausada and "FrankyCoach" in e.motivo


def test_pid_muerto_no_pausa(cfg):
    escribir_en_marcha(cfg, 2**22 + 12345)  # pid que no existe
    assert not pausa.Guardia(cfg).estado().pausada


def test_si_otro_programa_hereda_el_numero_de_una_noche_cortada_no_pausa(cfg):
    escribir_en_marcha(cfg, os.getpid())
    ruta = Path(cfg.pausa.franky_datos) / "en-marcha.json"
    antes = psutil.Process().create_time() - 2 * 86400  # lo escribió otro, dos días antes de nacer este proceso
    os.utime(ruta, (antes, antes))
    assert not pausa.Guardia(cfg).estado().pausada


def test_json_roto_no_pausa(cfg):
    (Path(cfg.pausa.franky_datos) / "en-marcha.json").write_text("{roto", encoding="utf8")
    assert not pausa.Guardia(cfg).estado().pausada


def test_tarea_running_pausa(cfg):
    cfg.pausa.tarea = "FrankyCoach diario"
    g = pausa.Guardia(cfg, comprobar_tarea=lambda nombre: nombre == "FrankyCoach diario")
    assert g.estado().pausada


def test_pausa_manual_gana_aunque_este_desactivada(cfg):
    cfg.pausa.activa = False
    jconfig.raiz().joinpath("PAUSA.txt").write_text("x", encoding="utf8")
    assert pausa.Guardia(cfg).estado().pausada


def test_desactivada_ignora_franky(cfg):
    cfg.pausa.activa = False
    escribir_en_marcha(cfg, os.getpid())
    assert not pausa.Guardia(cfg).estado().pausada


def test_cache_y_fresco(cfg):
    t = [0.0]
    g = pausa.Guardia(cfg, reloj=lambda: t[0])
    assert not g.estado().pausada
    escribir_en_marcha(cfg, os.getpid())
    assert not g.estado().pausada  # cacheado
    t[0] = cfg.pausa.cache_s + 1
    assert g.estado().pausada
    os.remove(Path(cfg.pausa.franky_datos) / "en-marcha.json")
    assert g.estado(fresco=True).pausada is False


def test_cargar_toml(tmp_path):
    ruta = tmp_path / "jarvis.toml"
    ruta.write_text('[pausa]\nactiva = false\ntarea = "X"\n', encoding="utf8")
    c = jconfig.cargar(ruta)
    assert c.pausa.activa is False and c.pausa.tarea == "X"
    ruta.write_text("[pausa]\nnoexiste = 1\n", encoding="utf8")
    with pytest.raises(ValueError):
        jconfig.cargar(ruta)


# --- Ollama -----------------------------------------------------------------

def cliente_falso(cargados: list[str], llamadas: list):
    def manejar(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": n} for n in cargados]})
        llamadas.append(json.loads(req.content))
        return httpx.Response(200, json={})
    return httpx.Client(base_url="http://ollama", transport=httpx.MockTransport(manejar))


def test_descargar_modelos():
    llamadas: list = []
    nombres = pausa.descargar_modelos("http://ollama", cliente=cliente_falso(["qwen3.5:4b"], llamadas))
    assert nombres == ["qwen3.5:4b"]
    assert llamadas == [{"model": "qwen3.5:4b", "keep_alive": 0}]


def test_descargar_con_ollama_apagado():
    def caido(req):
        raise httpx.ConnectError("no")
    c = httpx.Client(base_url="http://ollama", transport=httpx.MockTransport(caido))
    assert pausa.descargar_modelos("http://ollama", cliente=c) == []


def test_vigilante_descarga_solo_en_pausa(cfg):
    descargas = []
    g = pausa.Guardia(cfg)
    v = pausa.Vigilante(g, descargar=lambda host: descargas.append(host) or [])
    v.paso()
    assert descargas == []
    escribir_en_marcha(cfg, os.getpid())
    assert v.paso().pausada
    assert descargas == [cfg.pausa.ollama_host]


# --- Motor con guardia -------------------------------------------------------

class MotorFalso:
    def generate(self, *a, **k):
        return {"content": "hola"}

    async def stream(self, *a, **k):
        yield "ho"
        yield "la"

    async def stream_full(self, *a, **k):
        yield "x"


async def _juntar(gen):
    return [t async for t in gen]


def test_motor_con_guardia_activo(cfg):
    M = pausa.crear_motor_con_guardia(MotorFalso, pausa.Guardia(cfg))
    m = M()
    assert m.generate([], model="x") == {"content": "hola"}
    assert asyncio.run(_juntar(m.stream([], model="x"))) == ["ho", "la"]
    assert asyncio.run(_juntar(m.stream_full([], model="x"))) == ["x"]


def test_motor_con_guardia_en_pausa(cfg):
    escribir_en_marcha(cfg, os.getpid())
    m = pausa.crear_motor_con_guardia(MotorFalso, pausa.Guardia(cfg))()
    with pytest.raises(pausa.MotorEnPausa, match="FrankyCoach"):
        m.generate([], model="x")
    with pytest.raises(pausa.MotorEnPausa):
        asyncio.run(_juntar(m.stream([], model="x")))


def test_instalar_en_registro_real(cfg):
    from openjarvis.core.registry import EngineRegistry
    from openjarvis.engine.ollama import OllamaEngine

    entradas = EngineRegistry._entries()
    original = entradas["ollama"]
    try:
        g = pausa.Guardia(cfg)
        nuevo = pausa.instalar(g)
        assert EngineRegistry.get("ollama") is nuevo
        assert issubclass(nuevo, OllamaEngine)
        assert pausa.instalar(g) is nuevo  # idempotente
    finally:
        entradas["ollama"] = original


class MotorQueFalla:
    """Falla `fallos` veces como Ollama cuando el modelo escribe mal la llamada."""

    def __init__(self, fallos: int, error: str = "Ollama returned 500: expected element type <function>") -> None:
        self.fallos, self.error, self.veces = fallos, error, 0

    def _quizas(self) -> None:
        self.veces += 1
        if self.veces <= self.fallos:
            raise RuntimeError(self.error)

    def generate(self, *a, **k):
        self._quizas()
        return {"content": "hola"}

    async def stream(self, *a, **k):
        self._quizas()
        yield "hola"

    async def stream_full(self, *a, **k):
        yield "ya enviado"
        self._quizas()


def test_reintenta_llamadas_mal_escritas(cfg):
    M = pausa.crear_motor_con_guardia(MotorQueFalla, pausa.Guardia(cfg))
    assert M(2).generate([], model="x") == {"content": "hola"}
    assert asyncio.run(_juntar(M(2).stream([], model="x"))) == ["hola"]
    xml = "Ollama returned 500: XML syntax error on line 6: unexpected end element </parameter>"
    assert M(1, xml).generate([], model="x") == {"content": "hola"}
    for m, veces in ((M(9), pausa.INTENTOS), (M(9, "Ollama returned 500: otra cosa"), 1)):
        with pytest.raises(RuntimeError):
            m.generate([], model="x")
        assert m.veces == veces
    m = M(1)
    with pytest.raises(RuntimeError):  # ya había entregado texto: no se repite
        asyncio.run(_juntar(m.stream_full([], model="x")))
    assert m.veces == 1


def test_con_herramientas_precisa_y_razona():
    from openjarvis.core.types import Message, Role

    usuario, tras = ([Message(role=Role.USER, content="x")],), ([Message(role=Role.TOOL, content="x")],)
    f = pausa._con_precision
    assert f(usuario, {"temperature": 0.7}) == {"temperature": 0.7}  # sin herramientas no toca nada
    assert f(usuario, {"temperature": 0.7, "tools": [1], "max_tokens": 512}) == {
        "tools": [1], "temperature": 0.2, "think": True, "max_tokens": 2048}
    assert f(tras, {"temperature": 0.0, "tools": [1]}) == {"tools": [1], "temperature": 0.0}
    assert f(tras, {"tools": [1]}, 2)["think"] is True
