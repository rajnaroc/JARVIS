"""Agentes: la respuesta a trozos de un modelo gratis, como la espera el bucle de OpenJarvis."""

from __future__ import annotations

import threading
import time
from typing import Any

import httpx
import pytest
from openjarvis.core.types import Message, Role, ToolCall
from test_programar_modelos import Banco, sse

from jarvis_ext import ejecuciones, freellmapi
from jarvis_ext.agentes.motor import MotorGratis
from jarvis_ext.nube import ErrorNube

PREGUNTA = [Message(role=Role.USER, content="hola")]


def trozo(fin: str | None = None, **delta: Any) -> dict[str, Any]:
    return {"choices": [{"delta": delta, "finish_reason": fin}]}


def llama(i: int | None = 0, id_: str | None = None, nombre: str | None = None, args: Any = None) -> dict[str, Any]:
    return {k: v for k, v in {"index": i, "id": id_, "function": {k: v for k, v in {"name": nombre, "arguments": args}.items() if v is not None}}.items()
            if v is not None}


@pytest.fixture
def banco(monkeypatch, tmp_path):
    return Banco(monkeypatch, tmp_path)


def motor(b: Banco, limpiar: Any = lambda d: d) -> MotorGratis:
    b.reparto._vale = lambda _: True
    return MotorGratis(b.reparto, b, limpiar)


def test_junta_el_texto_y_lo_que_ha_gastado(banco):
    banco.respuestas["a"] = [sse(trozo(content="Hola, "), trozo(content="mundo"), trozo("stop"), {"choices": [], "usage": {"total_tokens": 7}})]
    r = motor(banco).generate(PREGUNTA)
    assert (r["content"], r["tool_calls"], r["finish_reason"], r["usage"]["total_tokens"]) == ("Hola, mundo", [], "stop", 7)


@pytest.mark.parametrize("trozos", [
    [llama(0, "x", "buscar", '{"que"'), llama(0, args=': "gatos"}'), llama(1, "y", "abrir", "{}")],
    [llama(None, "x", "buscar", '{"que": "gatos"}'), llama(None, "y", "abrir", "{}")],  # sin numerar
    [llama(None, "x", "buscar", '{"que"'), llama(None, args=': "gatos"}'), llama(None, "y", "abrir", "{}")],
    [llama(0, "x", "buscar", '{"que": "gatos"}'), llama(0, "y", "abrir", "{}")],  # todas con el cero
    [llama(0, "x", "buscar", {"que": "gatos"}), llama(1, "y", "abrir", {})],  # sin pasarlo a texto
])
def test_las_herramientas_lleguen_como_lleguen(banco, trozos):
    banco.respuestas["a"] = [sse(*(trozo(tool_calls=[t]) for t in trozos), trozo("tool_calls"))]
    r = motor(banco).generate(PREGUNTA, tools=[{"type": "function", "function": {"name": "buscar"}}])
    assert r["tool_calls"] == [{"id": "x", "name": "buscar", "arguments": '{"que": "gatos"}'}, {"id": "y", "name": "abrir", "arguments": "{}"}]
    assert banco.pedidos[0]["tools"][0]["function"]["name"] == "buscar"


@pytest.mark.parametrize("mala", [
    "data: {\"choices\": [{\"delta\": {\"content\": \"a med\"}}]}\n\n",  # se corta sin avisar
    sse(trozo(content="a med"), {"error": {"message": "x"}}),
    sse(trozo(reasoning_content="mmm…"), trozo("stop")),  # lo piensa y no contesta
])
def test_si_se_corta_pregunta_a_otro(banco, mala):
    banco.respuestas["a"] = [mala]
    assert motor(banco).generate(PREGUNTA)["content"] == "hola" and banco.quien() == ["a", "b"]


def test_si_se_cortan_todos_lo_dice(banco):
    banco.respuestas = {m: [sse(trozo(reasoning="mmm"), trozo("stop"))] * 5 for m in "ab"}
    with pytest.raises(ErrorNube, match="cortado 3 veces"):
        motor(banco).generate(PREGUNTA)
    assert len(banco.pedidos) == 3


def test_lo_que_sale_va_limpio_y_como_lo_quieren_los_proveedores(banco):
    m = motor(banco, lambda d: {**d, "messages": [{**x, "content": x["content"].replace("secreto", "[oculto]")} for x in d["messages"]]})
    m.generate([*PREGUNTA, Message(role=Role.ASSISTANT, tool_calls=[ToolCall("x", "buscar", "{}")]),
                Message(role=Role.TOOL, content="mi secreto", tool_call_id="x", name="buscar")])
    enviado = banco.pedidos[0]
    assert enviado["messages"][1]["tool_calls"][0]["function"] == {"name": "buscar", "arguments": "{}"}
    assert enviado["messages"][2] == {"role": "tool", "content": "mi [oculto]", "tool_call_id": "x"}
    assert enviado["stream"] and "tools" not in enviado


def test_pararlo_corta_una_respuesta_a_medias(monkeypatch, banco):
    class Lenta(httpx.AsyncByteStream):
        async def __aiter__(self):
            import asyncio

            yield sse(trozo(content="em")).split("data: [DONE]")[0].encode()
            await asyncio.sleep(30)

    monkeypatch.setattr(freellmapi, "_cliente", lambda: httpx.AsyncClient(transport=httpx.MockTransport(
        lambda _: httpx.Response(200, stream=Lenta(), headers={"x-routed-via": "e/a"}))))
    threading.Timer(0.3, lambda: setattr(banco, "parado", True)).start()
    empieza = time.monotonic()
    with pytest.raises(ejecuciones.EjecucionCancelada):
        motor(banco).generate(PREGUNTA)
    assert time.monotonic() - empieza < 3


def test_esperar_al_cupo_no_gasta_el_tiempo_del_agente():
    ahora = [0.0]
    t = ejecuciones.Testigo("a", reloj=lambda: ahora[0])
    t.limitar(60)
    ahora[0] = 50
    t.esperando("Sin cupo gratis por ahora")
    ahora[0] = 500
    t.comprobar()
    t.esperando("")
    assert t.queda() == 10 and t.actividad == ""
    ahora[0] = 511
    with pytest.raises(ejecuciones.EjecucionCancelada):
        t.comprobar()


def test_los_pasos_quedan_apuntados():
    t = ejecuciones.Testigo("a", reloj=lambda: 0.0)
    with t.paso("", "Busca «x»") as p:
        assert t.pasos[0]["bien"] is None
        p["bien"], p["nota"] = True, "3 resultados"
    with pytest.raises(ValueError), t.paso("Ayudante 1", "Abre x.es"):
        raise ValueError
    assert [(p["quien"], p["bien"], p["nota"]) for p in t.pasos] == [("", True, "3 resultados"), ("Ayudante 1", False, "")]
    t.contar("a/b")
    t.contar("a/b")
    assert t.peticiones == 2
