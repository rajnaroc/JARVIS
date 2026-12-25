"""Quién piensa: los modelos gratis de FreeLLMAPI, por turno.

OpenCode cree que habla con un solo modelo. Por aquí pasa cada petición suya, y aquí se decide a qué modelo va: el primero de
[programar] modelos que pueda. El que se queda sin cupo descansa y pasa al siguiente; si descansan todos, se espera un rato.
Antes de salir se tapan las contraseñas del proyecto (salida.py). Cada intento cuenta para el límite del día y del encargo.
Los agentes (agentes/motor.py) usan el mismo reparto con su propia lista y sus propios límites.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any, Protocol

import httpx

from jarvis_ext import freellmapi
from jarvis_ext.config import AgentesConfig, FreeLLMAPIConfig, ProgramarConfig
from jarvis_ext.nube import Contador, ErrorNube, leer_clave

log = logging.getLogger(__name__)

HERRAMIENTAS = frozenset({"read", "glob", "grep", "edit", "write", "shell", "webfetch"})
EMPEZAR_S = 180.0  # algunos mandan «espera» sin parar y no contestan nunca
_NO_SIRVE = frozenset({400, 404, 413, 422})  # no existe, no admite herramientas o la conversación no le cabe


class Interesado(Protocol):
    """El encargo que pide: puede pararse, lleva la cuenta y enseña qué pasa."""

    def comprobar(self) -> None: ...
    def contar(self, modelo: str) -> None: ...
    def esperando(self, texto: str) -> None: ...


def _de_opencode(nombre: str) -> bool:
    return nombre in HERRAMIENTAS or nombre.startswith("jarvis_")


class Reparto:
    def __init__(self, cfg: ProgramarConfig | AgentesConfig, libre: FreeLLMAPIConfig, contador: Contador, bloqueo: freellmapi.Bloqueo, *,
                 reloj: Callable[[], float] = time.monotonic, dormir: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 vale: Callable[[str], bool] = _de_opencode, seccion: str = "programar",
                 al_volver: str = "pulsa «Seguir» entonces y continúo donde lo he dejado") -> None:
        """`vale`: qué herramientas se le ofrecen al modelo. `seccion`: la de jarvis.toml de la que salen sus límites.
        `al_volver`: qué puede hacer el usuario cuando vuelva el cupo."""
        self.cfg, self.libre, self.contador, self.bloqueo = cfg, libre, contador, bloqueo
        self._vale, self.seccion, self._al_volver = vale, seccion, al_volver
        # Con una lista de empresas permitidas solo vale el perfil que montaste con ellas (freellmapi.py).
        self.modelos = list(cfg.modelos) if freellmapi.TODAS in libre.proveedores else [freellmapi.PERFIL]
        self._reloj, self._dormir = reloj, dormir
        self._descansa: dict[str, float] = {}
        self._fallos: dict[str, int] = {}

    def problema(self) -> str | None:
        """Por qué no se puede usar ahora, o None."""
        if not self.libre.activa:
            return "FreeLLMAPI está desactivado ([freellmapi] activa en jarvis.toml)"
        if freellmapi.TODAS not in self.libre.proveedores and (malas := self.bloqueo.leer()):
            return freellmapi._aviso(malas)  # noqa: SLF001
        if leer_clave(freellmapi.CREDENCIAL) is None:
            return "Falta la clave de FreeLLMAPI. Guárdala con: jarvisx freellmapi clave"
        if self.contador.hoy() >= self.cfg.max_dia:
            return f"Hoy ya se han hecho {self.cfg.max_dia} peticiones ([{self.seccion}] max_dia en jarvis.toml)"
        return None if freellmapi.en_marcha() else "FreeLLMAPI no está abierto. Ábrelo desde el menú Inicio."

    async def pedir(self, peticion: dict[str, Any], quien: Interesado, elegido: Callable[[str], None] | None = None) -> AsyncIterator[bytes]:
        """La respuesta del primer modelo que pueda, ya empezada. ErrorNube si no puede ninguno. `elegido`: a quién le ha tocado."""
        clave = leer_clave(freellmapi.CREDENCIAL)
        if clave is None:
            raise ErrorNube("Falta la clave de FreeLLMAPI. Guárdala con: jarvisx freellmapi clave")
        peticion = {**peticion, "tools": [h for h in peticion.get("tools") or [] if self._vale(_nombre(h))]}
        if not peticion["tools"]:
            del peticion["tools"]
        limite = self._reloj() + self.cfg.espera_cupo_s
        while True:
            for modelo in self.modelos:
                quien.comprobar()
                if self._descansa.get(modelo, 0) > self._reloj():
                    continue
                self.contador.sumar()
                try:
                    cliente, r = await freellmapi.abrir({**peticion, "model": modelo}, clave, self.libre.proveedores, self.bloqueo)
                    try:
                        principio, resto = await _empezar(r)
                    except BaseException:
                        await cliente.aclose()
                        raise
                except freellmapi.Cerrado:
                    raise
                except freellmapi.Rechazo as exc:
                    self._a_descansar(modelo, exc)
                    continue
                except ErrorNube as exc:
                    if freellmapi.TODAS not in self.libre.proveedores and self.bloqueo.leer():
                        raise  # lo ha recibido una empresa que no está en tu lista: no se manda nada más
                    self._a_descansar(modelo, freellmapi.Rechazo(str(exc), 504))
                    continue
                self._fallos.pop(modelo, None)
                if elegido:
                    elegido(modelo)
                quien.contar(freellmapi._limpio(r.headers.get("x-routed-via") or modelo))  # noqa: SLF001
                quien.esperando("")
                return _pasar(cliente, principio, resto)
            await self._esperar(limite, quien)

    def a_medias(self, modelo: str) -> None:
        """Empezó a contestar y no acabó: lo siguiente, a otro."""
        self._a_descansar(modelo, freellmapi.Rechazo("a medias", 502))

    def _a_descansar(self, modelo: str, exc: freellmapi.Rechazo) -> None:
        n = self._fallos[modelo] = self._fallos.get(modelo, 0) + 1
        if exc.codigo in _NO_SIRVE:
            espera = 3600.0 if n > 1 else 30.0  # a la primera puede ser solo esta petición
        else:
            espera = max(exc.espera_s or 0, min((60 if exc.codigo == 429 else 20) * 2 ** (n - 1), 1800))
        self._descansa[modelo] = self._reloj() + espera
        log.info("%s: %s no puede (%s), descansa %.0f s", self.seccion, modelo, exc.codigo, espera)

    async def _esperar(self, limite: float, quien: Interesado) -> None:
        vuelve = min(self._descansa[m] for m in self.modelos)
        falta = vuelve - self._reloj()
        if vuelve > limite:
            raise ErrorNube(f"Ahora mismo no queda cupo gratis en ningún modelo. El primero vuelve en {_rato(falta)}: {self._al_volver}.")
        quien.esperando(f"Sin cupo gratis por ahora: sigo en {_rato(falta)}")
        while (falta := vuelve - self._reloj()) > 0:
            quien.comprobar()
            await self._dormir(min(falta, 0.5))


def _rato(s: float) -> str:
    return f"{max(1, round(s))} s" if s < 90 else f"{round(s / 60)} min" if s < 5400 else f"{round(s / 3600)} h"


def _nombre(herramienta: Any) -> str:
    return str(((herramienta or {}).get("function") or {}).get("name") or "")


async def _empezar(r: httpx.Response) -> tuple[bytes, AsyncIterator[bytes]]:
    """Lee hasta que el modelo dice algo. Los gratuitos contestan a veces «200» y luego un error, o nada."""
    trozos = r.aiter_bytes()
    leido, visto = b"", 0
    try:
        async with asyncio.timeout(EMPEZAR_S):
            async for t in trozos:
                leido += t
                while (fin := leido.find(b"\n", visto)) >= 0:
                    linea, visto = leido[visto:fin].strip(), fin + 1
                    if _dice_algo(linea):
                        return leido, trozos
    except (httpx.HTTPError, TimeoutError) as exc:
        raise freellmapi.Rechazo(f"No ha llegado a contestar ({type(exc).__name__})", 504) from None
    raise freellmapi.Rechazo("Ha contestado vacío", 502)


def _dice_algo(linea: bytes) -> bool:
    if not linea.startswith(b"data:") or linea == b"data: [DONE]":
        return False
    try:
        d = json.loads(linea[5:])
        if d.get("error"):
            raise freellmapi.Rechazo("Ha contestado con un error", 502)
        delta = (d.get("choices") or [{}])[0].get("delta") or {}
    except (ValueError, AttributeError, TypeError):
        return False
    return any(delta.get(k) for k in ("content", "tool_calls", "reasoning_content", "reasoning"))


async def _pasar(cliente: httpx.AsyncClient, principio: bytes, resto: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    try:
        yield principio
        async for t in resto:
            yield t
    except httpx.HTTPError as exc:
        log.info("respuesta cortada (%s)", type(exc).__name__)  # quien la recibe la ve a medias y la repite
    finally:
        await cliente.aclose()
