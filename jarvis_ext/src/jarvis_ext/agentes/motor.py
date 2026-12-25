"""Los modelos gratis de Internet, como un motor más de OpenJarvis.

El bucle del agente es el de OpenJarvis y espera la respuesta entera. Los modelos gratis la mandan a trozos y a veces se cortan a la
mitad: aquí se junta y, si no ha llegado completa, se pide otra vez.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable, Coroutine, Sequence
from typing import Any

from openjarvis.core.types import Message
from openjarvis.engine._base import messages_to_dicts
from openjarvis.engine._stubs import InferenceEngine

from jarvis_ext.nube import ErrorNube
from jarvis_ext.programar.modelos import Interesado, Reparto

log = logging.getLogger(__name__)

INTENTOS = 3


class Cortada(Exception):
    """La respuesta no ha llegado entera."""


class MotorGratis(InferenceEngine):
    engine_id = "jarvis-gratis"
    is_cloud = True

    def __init__(self, reparto: Reparto, quien: Interesado, limpiar: Callable[[Any], Any]) -> None:
        """`limpiar` tapa las contraseñas de todo lo que sale."""
        self._reparto, self._quien, self._limpiar = reparto, quien, limpiar

    def generate(self, messages: Sequence[Message], *, model: str = "", temperature: float = 0.2, max_tokens: int = 8000,
                 **kwargs: Any) -> dict[str, Any]:
        """`model` no se usa: lo elige el reparto. No llamar desde el bucle del servidor."""
        peticion = self._limpiar({
            "messages": [_mensaje(m) for m in messages_to_dicts(messages)], "temperature": temperature, "max_tokens": max_tokens,
            "stream": True, "stream_options": {"include_usage": True}, **{k: kwargs[k] for k in ("tools", "tool_choice") if kwargs.get(k)}})
        for _ in range(INTENTOS):
            quien: list[str] = []
            try:
                return asyncio.run(_vigilada(self._pedir(peticion, quien), self._quien.comprobar))
            except Cortada as exc:
                log.info("agentes: %s %s, pregunto a otro", quien[0], exc)
                self._reparto.a_medias(quien[0])
        raise ErrorNube(f"Los modelos gratis se han cortado {INTENTOS} veces seguidas. Prueba dentro de un rato.")

    async def _pedir(self, peticion: dict[str, Any], quien: list[str]) -> dict[str, Any]:
        return await juntar(await self._reparto.pedir(peticion, self._quien, quien.append))

    async def stream(self, messages: Sequence[Message], *, model: str = "", temperature: float = 0.2, max_tokens: int = 8000,
                     **kwargs: Any) -> AsyncIterator[str]:
        yield (await asyncio.to_thread(self.generate, messages, model=model, temperature=temperature, max_tokens=max_tokens, **kwargs))["content"]

    def list_models(self) -> list[str]:
        return list(self._reparto.modelos)

    def health(self) -> bool:
        return self._reparto.problema() is None


def _mensaje(m: dict[str, Any]) -> dict[str, Any]:
    """Sin `name` en los resultados: con el número de la llamada basta, y hay proveedores que lo rechazan."""
    return {k: v for k, v in m.items() if k != "name"}


async def _vigilada(trabajo: Coroutine[Any, Any, dict[str, Any]], comprobar: Callable[[], None]) -> dict[str, Any]:
    """Espera la respuesta mirando a la vez si han parado al agente: un modelo puede tardar minutos."""
    tarea = asyncio.ensure_future(trabajo)
    try:
        while not (await asyncio.wait({tarea}, timeout=0.25))[0]:
            comprobar()
        return tarea.result()
    finally:
        if not tarea.done():
            tarea.cancel()
            await asyncio.wait({tarea})


async def juntar(trozos: AsyncIterator[bytes]) -> dict[str, Any]:
    """La respuesta como la espera OpenJarvis. `Cortada` si no ha llegado al final o no dice nada."""
    texto: list[str] = []
    llamadas: dict[Any, dict[str, str]] = {}
    fin, acabada, uso = "", False, {}
    async for linea in _lineas(trozos):
        acabada = acabada or linea == b"data: [DONE]"
        if acabada or not linea.startswith(b"data:"):
            continue
        try:
            d = json.loads(linea[5:])
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        if d.get("error"):
            raise Cortada("ha dado un error a la mitad")
        uso = d.get("usage") or uso
        for c in (d.get("choices") or [])[:1]:
            delta = c.get("delta") or {}
            texto.append(_texto(delta.get("content")))
            for x in delta.get("tool_calls") or []:
                _llamada(llamadas, x)
            fin = c.get("finish_reason") or fin
    contenido, pedidas = "".join(texto), [x for x in llamadas.values() if x["name"]]
    if not (fin or acabada):
        raise Cortada("se ha cortado")
    if not (contenido.strip() or pedidas):
        raise Cortada("ha contestado vacío")
    return {"content": contenido, "tool_calls": pedidas, "usage": uso, "finish_reason": fin or "stop"}


async def _lineas(trozos: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    resto = b""
    async for t in trozos:
        *enteras, resto = (resto + t).split(b"\n")
        for linea in enteras:
            yield linea.strip()
    yield resto.strip()


def _texto(contenido: Any) -> str:
    if isinstance(contenido, list):  # algunos lo mandan por partes
        return "".join(str(p.get("text") or "") for p in contenido if isinstance(p, dict))
    return contenido if isinstance(contenido, str) else ""


def _llamada(llamadas: dict[Any, dict[str, str]], trozo: dict[str, Any]) -> None:
    """Suma un trozo a la llamada que le toca. Hay modelos que no numeran, o que repiten el número con otro identificador."""
    numero, id_, f = trozo.get("index"), trozo.get("id"), trozo.get("function") or {}
    if numero is None:
        numero = f"id:{id_}" if id_ else next(reversed(llamadas), 0)
    if id_ and numero in llamadas and llamadas[numero]["id"] != id_ and f.get("name"):
        numero = f"id:{id_}"
    x = llamadas.setdefault(numero, {"id": "", "name": "", "arguments": ""})
    x["id"] = x["id"] or id_ or f"llamada_{len(llamadas)}"
    x["name"] = x["name"] or str(f.get("name") or "")
    argumentos = f.get("arguments")
    x["arguments"] += json.dumps(argumentos) if isinstance(argumentos, dict) else str(argumentos or "")
