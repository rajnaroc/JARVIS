"""Lo que JARVIS hace mientras contesta, por la ruta del chat y con el agente de OpenJarvis de verdad."""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jarvis_ext import config, directo, permisos


@pytest.fixture
def chat(monkeypatch):
    """`c.pedir(llamadas)`: el modelo pide esas herramientas y luego contesta. Devuelve lo que recibe la web."""
    from openjarvis.agents.orchestrator import OrchestratorAgent
    from openjarvis.core.events import EventBus
    from openjarvis.core.types import ToolResult
    from openjarvis.server.routes import router
    from openjarvis.tools._stubs import BaseTool, ToolSpec
    from openjarvis.tools.calculator import CalculatorTool

    class Web(BaseTool):
        tool_id = "web_search"
        spec = ToolSpec(name="web_search", description="", parameters={"type": "object", "properties": {}})

        def execute(self, **_):
            if c.falla:
                raise RuntimeError("sin red")
            return ToolResult(tool_name="web_search", content="x" * 5000, success=True)

    class Motor:
        engine_id = "ollama"

        def generate(self, _mensajes, **_):
            pide = c.guion.pop(0)
            return {"content": "" if pide else "Hecho.", "finish_reason": "stop", "usage": {}, "tool_calls": [
                {"id": str(i), "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(pide)]}

    c = SimpleNamespace(falla=False, si=True, guion=[])
    confirmar = SimpleNamespace(confirmar=lambda *_: c.si)
    permisos.instalar(permisos.Control(permisos.Politica(config.cargar()), confirmar, SimpleNamespace(anotar=lambda *_: None)))
    directo.instalar()
    directo.instalar()  # dos veces es lo mismo que una
    app, bus = FastAPI(), EventBus()
    app.include_router(router)
    app.state.engine, app.state.model, app.state.bus = Motor(), "m", bus
    app.state.agent = OrchestratorAgent(Motor(), "m", tools=[CalculatorTool(), Web()], bus=bus)
    web = TestClient(app)

    def pedir(*llamadas):
        c.guion = [llamadas, ()]
        r = web.post("/v1/chat/completions", json={"model": "m", "stream": True, "messages": [{"role": "user", "content": "x"}]})
        salida, evento = [], ""
        for linea in r.text.splitlines():
            if linea.startswith("event: "):
                evento = linea[7:]
            elif linea.startswith("data: {"):
                d = json.loads(linea[6:])
                texto = "".join((x.get("delta") or {}).get("content") or "" for x in d.get("choices") or [])
                salida += [(evento, d)] if evento else [("texto", texto)] if texto else []
            elif not linea:
                evento = ""
        assert r.text.rstrip().endswith("data: [DONE]")
        return salida

    c.pedir = pedir
    yield c
    directo.desinstalar()
    permisos.desinstalar()


def test_cuenta_cada_herramienta_antes_de_la_respuesta(chat) -> None:
    empieza, acaba, texto = chat.pedir(("calculator", {"expression": "2+3"}))
    assert empieza == ("tool_call_start", {"tool": "calculator", "arguments": '{"expression": "2+3"}'})
    assert acaba[0] == "tool_call_end" and acaba[1]["success"] and "5" in acaba[1]["result"] and acaba[1]["latency"] >= 0
    assert texto == ("texto", "Hecho.")


def test_lo_de_otros_se_ensena_sin_la_marca_y_recortado(chat) -> None:
    acaba = chat.pedir(("web_search", {"query": "x"}))[1][1]
    assert acaba["result"] == "x" * directo.MAX_TEXTO


def test_se_ve_que_espera_tu_permiso_y_lo_que_no_se_hizo(chat, monkeypatch) -> None:
    monkeypatch.setattr(permisos.Politica, "decidir",
                        lambda *_a, **_k: permisos.Decision(permisos.Veredicto.CONFIRMAR, "prueba"))
    chat.si = False
    eventos = chat.pedir(("calculator", {"expression": "2+3"}))
    assert [e for e, _ in eventos] == ["tool_call_start", "permiso", "permiso", "tool_call_end", "texto"]
    assert [d["esperando"] for e, d in eventos if e == "permiso"] == [True, False]
    assert not eventos[3][1]["success"] and "NO REALIZADA" in eventos[3][1]["result"]


def test_varias_a_la_vez_y_una_que_falla(chat) -> None:
    chat.falla = True  # el agente las lanza en hilos sueltos, que no heredan de qué chat son
    eventos = chat.pedir(("calculator", {"expression": "2+3"}), ("web_search", {"query": "x"}))
    acaban = {d["tool"]: d["success"] for e, d in eventos if e == "tool_call_end"}
    assert acaban == {"calculator": True, "web_search": False} and eventos[-1] == ("texto", "Hecho.")


def test_lo_de_una_tarea_o_la_consola_no_sale_en_el_chat(chat) -> None:
    vistos = []
    abierto = directo.Chat("orchestrator", vistos.append)
    directo._abiertos.append(abierto)
    try:
        directo.avisar("tarea-1", "tool_call_start", {})
        assert vistos == []
        hilo = threading.Thread(target=directo.avisar, args=("orchestrator", "tool_call_start", {}))
        hilo.start()
        hilo.join()
        assert len(vistos) == 1
    finally:
        directo._abiertos.remove(abierto)
    directo.avisar("orchestrator", "tool_call_start", {})  # nadie mira: no pasa nada
    chat.pedir(("calculator", {"expression": "1+1"}))
    assert directo._abiertos == []
