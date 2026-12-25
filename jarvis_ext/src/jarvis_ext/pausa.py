"""Pausa de JARVIS mientras FrankyCoach entrena.

Este PC es también el de producción de FrankyCoach: su rutina nocturna usa la
RTX 4060 (8 GB) y deja la RAM casi a cero. Mientras esté en marcha, JARVIS:

- no carga el modelo local (el motor «ollama» lanza MotorEnPausa con el motivo);
- descarga de Ollama cualquier modelo que tenga cargado (vigilante cada minuto).

Se considera que FrankyCoach está en marcha si:
1. datos-motor/en-marcha.json existe y sigue vivo el proceso que lo escribió (motor/diario.py), o
2. la tarea programada «FrankyCoach diario» está en estado Running.
Además, JARVIS/PAUSA.txt fuerza la pausa a mano.
"""

from __future__ import annotations

import dataclasses
import functools
import json
import logging
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, List, Optional

import httpx
import psutil

from jarvis_ext import ejecuciones, imagenes, tiempo
from jarvis_ext.config import JarvisConfig, PausaConfig

log = logging.getLogger("jarvis_ext.pausa")


class MotorEnPausa(RuntimeError):
    """El modelo local no se puede usar ahora (FrankyCoach entrenando o pausa manual)."""


@dataclass(frozen=True, slots=True)
class EstadoPausa:
    pausada: bool
    motivo: str = ""
    entrena: bool = False  # es por FrankyCoach, no porque lo hayas pausado tú


# Por si el reloj del PC se corrige justo al empezar la noche: ante la duda, JARVIS se aparta.
MARGEN_RELOJ_S = 60


def franky_en_marcha(datos_motor: Path) -> Optional[str]:
    """Motivo si sigue vivo el proceso que escribió en-marcha.json; None si no.

    No basta con que exista ese número de proceso: una noche cortada deja el fichero, y Windows da el número a otro
    programa (el 25-dic-2026 era una pestaña de Chrome). Quien lo escribió nació antes de escribirlo; el otro, después.
    """
    ruta = datos_motor / "en-marcha.json"
    try:
        m = json.loads(ruta.read_text(encoding="utf8"))
        escrito = ruta.stat().st_mtime
    except (OSError, ValueError):
        return None
    pid = m.get("pid") if isinstance(m, dict) else None
    if not isinstance(pid, int) or pid <= 0:
        return None
    try:
        if psutil.Process(pid).create_time() > escrito + MARGEN_RELOJ_S:
            return None
    except psutil.Error:
        return None
    return f"FrankyCoach está entrenando ({m.get('tipo', '?')}, pid {pid})"


def tarea_en_marcha(nombre: str) -> bool:
    """¿Está la tarea programada en estado Running? (estado en inglés: no depende del idioma)."""
    if not nombre:
        return False
    orden = f"(Get-ScheduledTask -TaskName '{nombre.replace(chr(39), '')}' -ErrorAction Stop).State"
    try:
        p = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", orden],
            capture_output=True, text=True, timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return p.stdout.strip() == "Running"


class Guardia:
    """Decide si JARVIS está en pausa. Cachea la respuesta cache_s segundos."""

    def __init__(
        self,
        cfg: JarvisConfig,
        *,
        reloj: Callable[[], float] = time.monotonic,
        comprobar_tarea: Callable[[str], bool] = tarea_en_marcha,
    ) -> None:
        self._cfg = cfg
        self._reloj = reloj
        self._comprobar_tarea = comprobar_tarea
        self._cache: Optional[tuple[float, EstadoPausa]] = None
        self._lock = threading.Lock()

    @property
    def pausa(self) -> PausaConfig:
        return self._cfg.pausa

    def _calcular(self) -> EstadoPausa:
        if self._cfg.fichero_pausa_manual.exists():
            return EstadoPausa(True, f"pausa manual ({self._cfg.fichero_pausa_manual})")
        if not self.pausa.activa:
            return EstadoPausa(False)
        motivo = franky_en_marcha(Path(self.pausa.franky_datos))
        if motivo:
            return EstadoPausa(True, motivo, entrena=True)
        if self._comprobar_tarea(self.pausa.tarea):
            return EstadoPausa(True, f"la tarea «{self.pausa.tarea}» está en marcha", entrena=True)
        return EstadoPausa(False)

    def estado(self, *, fresco: bool = False) -> EstadoPausa:
        with self._lock:
            ahora = self._reloj()
            if not fresco and self._cache and ahora - self._cache[0] < self.pausa.cache_s:
                return self._cache[1]
            e = self._calcular()
            self._cache = (ahora, e)
            return e

    def ultimo(self) -> EstadoPausa:
        """Lo último que se sabe, sin volver a preguntar a Windows (cuesta 1,7 s). Para la web.

        El Vigilante lo renueva cada `intervalo_s`.
        """
        cache = self._cache
        return cache[1] if cache else self.estado()

    def comprobar(self) -> None:
        e = self.estado()
        if e.pausada:
            raise MotorEnPausa(
                f"JARVIS está en pausa: {e.motivo}. El modelo local no se usa para no "
                "quitar GPU ni RAM al entreno. Volverá solo cuando termine."
            )


# ---------------------------------------------------------------------------
# Ollama: descargar modelos cargados
# ---------------------------------------------------------------------------

def descargar_modelos(host: str, *, cliente: Optional[httpx.Client] = None) -> List[str]:
    """Descarga de memoria todos los modelos que Ollama tenga cargados. Devuelve sus nombres."""
    propio = cliente is None
    c = cliente or httpx.Client(base_url=host, timeout=30.0)
    try:
        try:
            cargados = c.get("/api/ps").json().get("models", [])
        except (httpx.HTTPError, ValueError):
            return []  # Ollama apagado: no hay nada que descargar
        nombres = []
        for m in cargados:
            nombre = m.get("name") or m.get("model")
            if not nombre:
                continue
            try:
                c.post("/api/generate", json={"model": nombre, "keep_alive": 0}).raise_for_status()
                nombres.append(nombre)
            except httpx.HTTPError as exc:
                log.warning("no se pudo descargar %s: %s", nombre, exc)
        return nombres
    finally:
        if propio:
            c.close()


class Vigilante(threading.Thread):
    """Hilo que, mientras haya pausa, descarga los modelos de Ollama."""

    def __init__(self, guardia: Guardia, *, descargar: Callable[[str], List[str]] = descargar_modelos) -> None:
        super().__init__(name="jarvis-pausa", daemon=True)
        self._guardia = guardia
        self._descargar = descargar
        self._parar = threading.Event()
        self.ultimo: Optional[EstadoPausa] = None

    def paso(self) -> EstadoPausa:
        e = self._guardia.estado(fresco=True)
        if e.pausada:
            descargados = self._descargar(self._guardia.pausa.ollama_host)
            if descargados:
                log.info("pausa (%s): descargados %s", e.motivo, ", ".join(descargados))
        # se avisa de cada cambio; al arrancar, solo si ya está en pausa (activo es lo normal)
        if (self.ultimo is None and e.pausada) or (self.ultimo is not None and self.ultimo.pausada != e.pausada):
            log.info("JARVIS %s%s", "en pausa: " if e.pausada else "activo", e.motivo)
        self.ultimo = e
        return e

    def run(self) -> None:
        while not self._parar.is_set():
            try:
                self.paso()
            except Exception:  # noqa: BLE001 - el vigilante no debe tirar el servidor
                log.exception("fallo del vigilante de pausa")
            self._parar.wait(self._guardia.pausa.intervalo_s)

    def parar(self) -> None:
        self._parar.set()


# ---------------------------------------------------------------------------
# Motor Ollama con guardia
# ---------------------------------------------------------------------------

INTENTOS = 3
# Con herramientas hace falta precisión, no variedad. La API web pide 0,7 aunque config.toml diga otra cosa.
TEMPERATURA_HERRAMIENTAS = 0.2


def _con_precision(args: tuple[Any, ...], kwargs: dict[str, Any], intento: int = 1) -> dict[str, Any]:
    """Con herramientas: temperatura baja, y razonar cuando hay que decidir si se usa una.

    Medido el 12-dic-2026 con qwen3.5:9b. Sin razonar, se inventa el dato en vez de llamar a la
    herramienta (acierta 28 de 44) y escribe mal la llamada (12 de 20 en «crea el archivo…»).
    Razonando, 42 de 44; con la regla final de SOUL.md, 44 de 44. Cuesta unos 4 s en vez de 2.
    Tras el resultado de una herramienta solo queda contarlo: ahí no se razona, salvo reintento.
    """
    if not kwargs.get("tools"):
        return kwargs
    kwargs = {**kwargs, "temperature": min(kwargs.get("temperature", 1.0), TEMPERATURA_HERRAMIENTAS)}
    mensajes = args[0] if args else kwargs.get("messages") or []
    decide = bool(mensajes) and getattr(mensajes[-1], "role", None) == "user"
    if decide or intento > 1:
        kwargs["think"] = True
        kwargs["max_tokens"] = max(kwargs.get("max_tokens", 0), 2048)  # el razonamiento también gasta
    return kwargs


def _preparar(args: tuple[Any, ...], kwargs: dict[str, Any]) -> tuple[tuple[Any, ...], dict[str, Any]]:
    """Las marcas «[imagen:…]» de los mensajes, cambiadas por las imágenes, y el día que es. Solo pasa aquí: en este PC."""
    if args:
        return (_con_fecha(imagenes.poner(args[0])), *args[1:]), kwargs
    return args, {**kwargs, "messages": _con_fecha(imagenes.poner(kwargs["messages"]))} if kwargs.get("messages") else kwargs


def _con_fecha(mensajes: list[Any]) -> list[Any]:
    """Al final de las instrucciones, y solo el día: con la hora, el modelo tendría que releerlas enteras cada minuto."""
    for i, m in enumerate(mensajes):
        if m.role == "system":
            return [*mensajes[:i], dataclasses.replace(m, content=f"{m.content}\n\nHoy es {tiempo.hoy()}."), *mensajes[i + 1:]]
    return mensajes


def llamada_mal_escrita(exc: Exception) -> bool:
    """¿Ha rechazado Ollama la respuesta porque el modelo escribió mal la llamada a una herramienta?

    Medido el 12-dic-2026 con qwen3.5:9b y file_write: entre 1 de 8 y 6 de cada 10 veces, según la petición.
    Ollama lo devuelve como error 500: «expected element type <function> but have <parameter>»
    o «XML syntax error on line 6: unexpected end element </parameter>».
    """
    return any(t in str(exc) for t in ("expected element type", "XML syntax error"))


def crear_motor_con_guardia(base: type, guardia: Guardia) -> type:
    """Subclase del motor de Ollama de OpenJarvis.

    Comprueba la pausa antes de generar y repite la generación si el modelo escribió mal la
    llamada a una herramienta. Repetir es seguro: la herramienta todavía no se ha ejecutado.
    """

    class OllamaConGuardia(base):  # type: ignore[misc, valid-type]
        _guardia_jarvis = guardia

        # Una ejecución de agente usa su propio cliente HTTP, para poder cortarla sin cortar el chat.
        @property
        def _client(self) -> Any:
            return ejecuciones.cliente_del_hilo() or self.__dict__["_cliente_comun"]

        @_client.setter
        def _client(self, cliente: Any) -> None:
            self.__dict__["_cliente_comun"] = cliente

        def _generar(self, args: Any, kwargs: Any) -> Any:
            testigo = ejecuciones.actual()
            generar = functools.partial(super().generate, *args, **kwargs)
            if testigo is None:
                return generar()
            comun = self._client
            return testigo.llamar(generar, lambda: httpx.Client(base_url=comun.base_url, timeout=comun.timeout))

        def generate(self, *args: Any, **kwargs: Any) -> Any:
            args, kwargs = _preparar(args, kwargs)
            for intento in range(1, INTENTOS + 1):
                self._guardia_jarvis.comprobar()
                try:
                    return self._generar(args, _con_precision(args, kwargs, intento))
                except RuntimeError as exc:
                    if intento == INTENTOS or not llamada_mal_escrita(exc):
                        raise
                    log.info("llamada a herramienta mal escrita por el modelo; reintento %d", intento)

        async def stream(self, *args: Any, **kwargs: Any):  # type: ignore[override]
            async for trozo in self._repetir(super().stream, args, kwargs):
                yield trozo

        async def stream_full(self, *args: Any, **kwargs: Any):  # type: ignore[override]
            async for trozo in self._repetir(super().stream_full, args, kwargs):
                yield trozo

        async def _repetir(self, generar: Callable[..., Any], args: Any, kwargs: Any):
            """Reintenta solo si aún no se ha entregado nada: lo ya enviado no se puede retirar."""
            args, kwargs = _preparar(args, kwargs)
            for intento in range(1, INTENTOS + 1):
                self._guardia_jarvis.comprobar()
                entregado = False
                try:
                    async for trozo in generar(*args, **_con_precision(args, kwargs, intento)):
                        entregado = True
                        yield trozo
                    return
                except RuntimeError as exc:
                    if entregado or intento == INTENTOS or not llamada_mal_escrita(exc):
                        raise
                    log.info("llamada a herramienta mal escrita por el modelo; reintento %d", intento)

    OllamaConGuardia.__name__ = OllamaConGuardia.__qualname__ = "OllamaConGuardia"
    return OllamaConGuardia


def instalar(guardia: Guardia) -> type:
    """Sustituye la entrada «ollama» de EngineRegistry por la versión con guardia.

    Se mantiene la clave «ollama» porque el catálogo, el descubrimiento de motores
    y la interfaz dependen de ese nombre. Idempotente.
    """
    from openjarvis.core.registry import EngineRegistry
    from openjarvis.engine.ollama import OllamaEngine

    entradas = EngineRegistry._entries()  # noqa: SLF001 - API interna, sin método de reemplazo
    actual = entradas.get("ollama", OllamaEngine)
    if getattr(actual, "_guardia_jarvis", None) is not None:
        return actual
    nuevo = crear_motor_con_guardia(actual, guardia)
    entradas["ollama"] = nuevo
    return nuevo
