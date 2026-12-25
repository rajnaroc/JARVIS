"""Programar: a qué modelo gratis va cada petición."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from jarvis_ext import ejecuciones, freellmapi
from jarvis_ext.config import FreeLLMAPIConfig, ProgramarConfig
from jarvis_ext.nube import Contador, ErrorNube
from jarvis_ext.programar import modelos

BIEN = [{"choices": [{"delta": {"role": "assistant", "content": ""}}]}, {"choices": [{"delta": {"content": "hola"}}]}]


def sse(*trozos: Any) -> str:
    return "".join(f"data: {json.dumps(t)}\n\n" for t in trozos) + "data: [DONE]\n\n"


class Banco:
    """FreeLLMAPI de mentira, con un reloj que solo anda al dormir."""

    def __init__(self, monkeypatch: Any, tmp: Any, **cfg: Any) -> None:
        self.t, self.pedidos, self.contados, self.dicho, self.parado = 100.0, [], [], [], False
        self.respuestas: dict[str, list[Any]] = {}
        proveedores = cfg.pop("proveedores", ["*"])
        self.cfg = ProgramarConfig(**{"modelos": ["a", "b"], "espera_cupo_s": 300, "max_dia": 100, **cfg})
        self.bloqueo = freellmapi.Bloqueo(tmp / "b.json")
        self.reparto = modelos.Reparto(self.cfg, FreeLLMAPIConfig(activa=True, proveedores=proveedores), Contador(tmp / "c.json", self.cfg.max_dia),
                                       self.bloqueo, reloj=lambda: self.t, dormir=self.dormir)
        monkeypatch.setattr(modelos, "leer_clave", lambda _: "clave")
        monkeypatch.setattr(freellmapi, "en_marcha", lambda: True)
        monkeypatch.setattr(freellmapi, "_cliente", lambda: httpx.AsyncClient(transport=httpx.MockTransport(self.contesta)))

    async def dormir(self, s: float) -> None:
        self.t += s

    def contesta(self, r: httpx.Request) -> httpx.Response:
        p = json.loads(r.content)
        self.pedidos.append(p)
        cola = self.respuestas.get(p["model"], [])
        x = cola.pop(0) if cola else sse(*BIEN)
        if isinstance(x, Exception):
            raise x
        if isinstance(x, tuple):
            return httpx.Response(x[0], text=x[1])
        return httpx.Response(200, content=x, headers={"x-routed-via": f"empresa/{p['model']}"})

    # El encargo que pide
    def comprobar(self) -> None:
        if self.parado:
            raise ejecuciones.EjecucionCancelada("parado")

    def contar(self, modelo: str) -> None:
        self.contados.append(modelo)

    def esperando(self, texto: str) -> None:
        if texto:
            self.dicho.append(texto)

    def pide(self, **p: Any) -> str:
        async def todo() -> str:
            flujo = await self.reparto.pedir({"model": "gratis", "stream": True, "messages": [], **p}, self)
            return b"".join([t async for t in flujo]).decode()

        return asyncio.run(todo())

    def quien(self) -> list[str]:
        q, self.pedidos = [p["model"] for p in self.pedidos], []
        return q


@pytest.fixture
def banco(monkeypatch, tmp_path):
    return lambda **k: Banco(monkeypatch, tmp_path, **k)


def test_uno_que_dice_espera_y_no_contesta_nunca(banco, monkeypatch):
    async def espera() -> Any:
        while True:
            yield b": procesando\n\n"
            await asyncio.sleep(0.01)

    monkeypatch.setattr(modelos, "EMPEZAR_S", 0.2)
    b = banco()
    b.respuestas["a"] = [espera()]
    assert b.pide() == sse(*BIEN) and b.quien() == ["a", "b"]


def test_el_primero_que_pueda_y_descansa_el_que_no(banco):
    b = banco()
    assert b.pide() == sse(*BIEN) and b.quien() == ["a"]
    b.respuestas["a"] = [(429, '{"error": {"message": "…the first comes back in about 2 minutes"}}')]
    b.pide()
    assert b.quien() == ["a", "b"]
    b.t += 119
    b.pide()
    assert b.quien() == ["b"]
    b.t += 2
    b.pide()
    assert b.quien() == ["a"] and b.contados[-1] == "empresa/a" and b.reparto.contador.hoy() == 5


@pytest.mark.parametrize("mala", [
    (200, ""), "", sse({"error": {"message": "x"}}), sse({"choices": [{"delta": {"role": "assistant", "content": ""}, "finish_reason": "stop"}]}),
    "data: esto no es json\n\n", httpx.ReadError("se corta"), (502, "x"), (404, "x"), (413, "x")])
def test_lo_que_no_vale_pasa_al_siguiente(banco, mala):
    """También una respuesta «200» que trae un error dentro, o nada."""
    b = banco()
    b.respuestas["a"] = [mala]
    assert "hola" in b.pide() and b.quien() == ["a", "b"] and b.contados == ["empresa/b"]


def test_un_modelo_que_no_sirve_se_deja_una_hora(banco):
    b = banco()
    b.respuestas["a"] = [(422, "none of your available models support tools")] * 2
    b.pide()
    b.t += 31
    b.pide()
    b.t += 3000
    b.pide()
    assert b.quien() == ["a", "b", "a", "b", "b"]


def test_espera_a_que_vuelva_el_cupo(banco):
    b = banco()
    b.respuestas = {"a": [(429, "comes back in about 90 seconds")], "b": [(429, "comes back in about 2 minutes")]}
    b.pide()
    assert b.quien() == ["a", "b", "a"] and 189 <= b.t <= 192 and "sigo en" in b.dicho[0] and b.contados == ["empresa/a"]


def test_no_espera_mas_de_la_cuenta(banco):
    b = banco()
    b.respuestas = {"a": [(429, "comes back in about 3 hours")], "b": [(429, "comes back in about 9 minutes")]}
    assert [modelos._rato(s) for s in (0.2, 80, 600, 82_560)] == ["1 s", "80 s", "10 min", "23 h"]  # noqa: SLF001
    with pytest.raises(ErrorNube, match="vuelve en 9 min.*Seguir"):
        b.pide()
    assert b.t == 100


def test_se_puede_parar_mientras_espera(banco):
    b = banco()
    b.respuestas = {m: [(429, "comes back in about 1 minute")] for m in "ab"}

    async def y_paran(s: float) -> None:
        b.t += s
        b.parado = b.t > 110

    b.reparto._dormir = y_paran  # noqa: SLF001
    with pytest.raises(ejecuciones.EjecucionCancelada):
        b.pide()
    assert b.t < 112 and len(b.pedidos) == 2


def test_tope_del_dia(banco):
    b = banco(max_dia=2)
    b.pide()
    b.pide()
    assert "2 peticiones" in b.reparto.problema()
    with pytest.raises(ErrorNube):
        b.pide()
    assert len(b.pedidos) == 2


def test_solo_herramientas_conocidas(banco):
    b = banco()
    h = [{"type": "function", "function": {"name": n}} for n in ("read", "jarvis_probar_web", "opencode_worktree_remove", "task")]
    b.pide(tools=h)
    b.pide(tools=h[2:])
    assert [x["function"]["name"] for x in b.pedidos[0]["tools"]] == ["read", "jarvis_probar_web"] and "tools" not in b.pedidos[1]


def test_con_lista_de_empresas_solo_vale_tu_perfil(banco):
    """Y si contesta otra, no se manda nada más."""
    b = banco(proveedores=["empresa"])
    b.pide()
    assert b.quien() == [freellmapi.PERFIL]
    b.reparto.libre.proveedores = ["google"]
    with pytest.raises(ErrorNube, match="empresa, que no está en tu lista"):
        b.pide()
    assert len(b.pedidos) == 1 and "empresa" in b.reparto.problema()


def test_por_que_no_se_puede(banco, monkeypatch):
    b = banco()
    assert b.reparto.problema() is None
    monkeypatch.setattr(freellmapi, "en_marcha", lambda: False)
    assert "no está abierto" in b.reparto.problema()
    monkeypatch.setattr(modelos, "leer_clave", lambda _: None)
    assert "clave" in b.reparto.problema()
    with pytest.raises(ErrorNube, match="clave"):
        b.pide()
    b.reparto.libre.activa = False
    assert "desactivado" in b.reparto.problema() and not b.pedidos
