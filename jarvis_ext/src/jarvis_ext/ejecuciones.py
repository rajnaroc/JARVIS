"""Ejecuciones de agentes en marcha: cancelarlas y limitar su tiempo.

Cada ejecución lleva un `Testigo`. Se mira antes de cada llamada al modelo, antes de cada herramienta y
mientras se espera un permiso. Una llamada al modelo a medias también se corta.
"""

from __future__ import annotations

import contextlib
import threading
import time
from typing import Any, Callable, Iterator, Optional

import httpx

_hilo = threading.local()
_activas: dict[str, "Testigo"] = {}
_candado = threading.Lock()


def _crear_cancelada() -> type[Exception]:
    from openjarvis.agents.errors import FatalError

    class EjecucionCancelada(FatalError):
        """Se ha parado a propósito: no se reintenta."""

    return EjecucionCancelada


EjecucionCancelada = _crear_cancelada()


class Testigo:
    """Estado de una ejecución: si la han cancelado y cuánto tiempo le queda."""

    def __init__(self, agente: str, *, reloj: Callable[[], float] = time.monotonic) -> None:
        self.agente = agente
        self.motivo = ""
        self.id = 0  # fila en el historial
        self.programada = False
        self.intentos = 0
        self.agotada = False  # True si la paró el límite de tiempo y no una persona
        self._reloj = reloj
        self._limite: Optional[float] = None
        self._segundos = 0.0
        self._parar = threading.Event()
        self._cliente: Optional[httpx.Client] = None

    @property
    def cancelada(self) -> bool:
        return self._parar.is_set()

    def limitar(self, segundos: float) -> None:
        """Pone en marcha el reloj. No se cuenta el tiempo esperando turno."""
        self._limite = self._reloj() + segundos
        self._segundos = segundos

    def cancelar(self, motivo: str) -> None:
        if not self.cancelada:
            self.motivo = motivo
            self._parar.set()
        cliente = self._cliente
        if cliente is not None:  # corta la respuesta que Ollama estuviera generando
            with contextlib.suppress(Exception):
                cliente.close()

    def comprobar(self) -> None:
        if not self.cancelada and self._limite is not None and self._reloj() >= self._limite:
            self.agotada = True
            self.cancelar(f"ha pasado de {self._segundos / 60:g} minutos")
        if self.cancelada:
            raise EjecucionCancelada(f"Cancelada: {self.motivo}")

    @contextlib.contextmanager
    def sin_contar(self) -> Iterator[None]:
        """Lo que se espera a una persona no gasta su tiempo."""
        empieza = self._reloj()
        try:
            yield
        finally:
            if self._limite is not None:
                self._limite += self._reloj() - empieza

    def dormir(self, segundos: float) -> None:
        """Como time.sleep, pero se despierta si la cancelan."""
        fin = self._reloj() + segundos
        while (queda := fin - self._reloj()) > 0:
            self.comprobar()
            self._parar.wait(min(queda, 0.5))
        self.comprobar()

    def llamar(self, funcion: Callable[[], Any], crear_cliente: Callable[[], httpx.Client]) -> Any:
        """Ejecuta `funcion` en otro hilo con un cliente HTTP propio y la abandona si cancelan.

        El cliente es propio porque al cancelar se cierra: con el compartido se cortaría también el chat.
        """
        self.comprobar()
        salida: dict[str, Any] = {}
        hecho = threading.Event()
        self._cliente = crear_cliente()

        def trabajo() -> None:
            _hilo.cliente = self._cliente
            try:
                salida["valor"] = funcion()
            except BaseException as exc:  # noqa: BLE001 - se relanza en el hilo del agente
                salida["error"] = exc
            finally:
                hecho.set()

        threading.Thread(target=trabajo, name=f"jarvis-modelo-{self.agente}", daemon=True).start()
        try:
            while not hecho.wait(0.25):
                self.comprobar()
            self.comprobar()  # si se cortó la conexión al cancelar, manda la cancelación
        finally:
            cliente, self._cliente = self._cliente, None
            with contextlib.suppress(Exception):
                cliente.close()  # type: ignore[union-attr]
        if "error" in salida:
            raise salida["error"]
        return salida["valor"]


def cliente_del_hilo() -> Optional[httpx.Client]:
    """Cliente HTTP de la ejecución que usa este hilo, o None si es el chat."""
    return getattr(_hilo, "cliente", None)


def actual() -> Optional[Testigo]:
    """Ejecución a la que pertenece este hilo."""
    return getattr(_hilo, "testigo", None)


def de_agente(agente: str) -> Optional[Testigo]:
    with _candado:
        return _activas.get(agente)


@contextlib.contextmanager
def en_hilo(testigo: Optional[Testigo]) -> Iterator[None]:
    """Asocia el hilo a una ejecución (las herramientas pueden correr en otro hilo que el agente)."""
    antes = actual()
    _hilo.testigo = testigo
    try:
        yield
    finally:
        _hilo.testigo = antes


@contextlib.contextmanager
def abrir(agente: str) -> Iterator[Testigo]:
    testigo = Testigo(agente)
    with _candado:
        _activas[agente] = testigo
    try:
        with en_hilo(testigo):
            yield testigo
    finally:
        with _candado:
            if _activas.get(agente) is testigo:
                del _activas[agente]


def cancelar(agente: str, motivo: str = "la has parado tú") -> bool:
    """Para la ejecución en marcha de ese agente. False si no hay ninguna."""
    testigo = de_agente(agente)
    if testigo is None:
        return False
    testigo.cancelar(motivo)
    return True


def cancelar_todas(motivo: str) -> int:
    with _candado:
        testigos = list(_activas.values())
    for t in testigos:
        t.cancelar(motivo)
    return len(testigos)
