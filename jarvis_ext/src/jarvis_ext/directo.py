"""Lo que JARVIS hace mientras contesta, en directo en el chat.

OpenJarvis manda la respuesta entera al acabar y hasta entonces la web solo puede poner «Pensando…». Aquí se cuelan entre
medias los avisos de cada herramienta, con los nombres de evento que la web de OpenJarvis ya entendía («tool_call_start» y
«tool_call_end») y uno propio, «permiso», mientras se espera tu sí.
"""

from __future__ import annotations

import asyncio
import functools
import json
from collections.abc import AsyncIterable, AsyncIterator, Callable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

MAX_TEXTO = 2000  # la web lo guarda con la conversación, y el navegador solo deja 5 MB para todas


@dataclass(eq=False, slots=True)
class Chat:
    """Una respuesta que se está mandando a la web."""

    agente: str
    poner: Callable[[str], Any]


_chat: ContextVar[Chat | None] = ContextVar("jarvis_chat", default=None)
_abiertos: list[Chat] = []


def avisar(agente: str, evento: str, datos: dict[str, Any]) -> None:
    """A la conversación que lo ha pedido. Si nadie mira (la consola, una tarea programada), no hace nada."""
    # El agente lanza varias herramientas a la vez en hilos que no saben de qué chat son: ahí vale su nombre.
    chats = [mio] if (mio := _chat.get()) else [c for c in list(_abiertos) if c.agente == agente]
    for chat in chats:
        try:
            chat.poner(f"event: {evento}\ndata: {json.dumps(datos, ensure_ascii=False)}\n\n")
        except RuntimeError:
            pass  # el servidor se está cerrando


async def con_avisos(cuerpo: AsyncIterable[Any], agente: str) -> AsyncIterator[Any]:
    """La respuesta de OpenJarvis tal cual, con los avisos de herramientas entre medias."""
    cola: asyncio.Queue[Any] = asyncio.Queue()
    bucle = asyncio.get_running_loop()
    chat = Chat(agente, lambda texto: bucle.call_soon_threadsafe(cola.put_nowait, texto))

    async def pasar() -> None:
        _chat.set(chat)  # lo hereda el hilo en el que trabaja el agente
        try:
            async for trozo in cuerpo:
                cola.put_nowait(trozo)
        finally:
            cola.put_nowait(None)

    _abiertos.append(chat)
    tarea = asyncio.create_task(pasar())
    try:
        while (trozo := await cola.get()) is not None:
            yield trozo
        await tarea  # si ha fallado, que se sepa
    finally:
        _abiertos.remove(chat)
        tarea.cancel()


def instalar() -> None:
    """Idempotente. Envuelve la respuesta del agente en el chat; lo demás de esa ruta no cambia."""
    from openjarvis.server import routes

    original = getattr(routes._handle_agent_stream, "_jarvis_original", routes._handle_agent_stream)

    @functools.wraps(original)
    async def _handle_agent_stream(agent: Any, *args: Any, **kwargs: Any) -> Any:
        respuesta = await original(agent, *args, **kwargs)
        ejecutor = getattr(agent, "_executor", None)
        respuesta.body_iterator = con_avisos(respuesta.body_iterator, getattr(ejecutor, "_agent_id", ""))
        return respuesta

    _handle_agent_stream._jarvis_original = original  # type: ignore[attr-defined]
    routes._handle_agent_stream = _handle_agent_stream


def desinstalar() -> None:
    """Deja la ruta como estaba (para los tests)."""
    from openjarvis.server import routes

    routes._handle_agent_stream = getattr(routes._handle_agent_stream, "_jarvis_original", routes._handle_agent_stream)
