"""Escucha continua para la ventana de JARVIS: WebSocket /v1/jarvis/voz.

El navegador manda el micrófono (16 kHz, mono, int16, bloques de 32 ms, ya sin eco) y aquí se decide si una frase iba
con JARVIS, igual que en `jarvisx voz`. De pensar, hablar y pedir permisos se encarga la web por sus rutas de siempre.

Navegador -> servidor: audio en binario, y {"estado": "libre" | "ocupado" | "hablando", "atento": bool}.
Servidor -> navegador: {"tipo": ...}
    listo       el micrófono ya se atiende
    atento      activo: no hace falta decir «Jarvis»
    frase       accion: orden | llamada | despedida; texto
    interrumpe  estás hablando encima: hay que callarse
    pausa       motivo («» al acabar)
    error       texto

El audio no se guarda. Lo que no iba con JARVIS se descarta aquí: ni se manda al navegador ni se anota, y casi siempre sin
llegar a transcribirlo (oido.py).

Con `?fondo=1` es el icono de la bandeja escuchando sin ventana (fondo.py): se calla si te escucha una ventana, para que no
contesten los dos, y no se le puede hablar encima, porque ahí nadie quita el eco de los altavoces.

GET y POST /v1/jarvis/voz/timbre: qué voces hay (timbre.py), cuál está elegida y cambiarla. Vale para todos los aparatos.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import time
from collections.abc import Callable
from typing import Any

import numpy as np

from jarvis_ext import oido, timbre, voz
from jarvis_ext.config import VozConfig
from jarvis_ext.pausa import Guardia

log = logging.getLogger(__name__)

BYTES_BLOQUE = voz.BLOQUE * 2
MAX_MENSAJE = BYTES_BLOQUE * 16
FRASES_EN_ESPERA = 3


class Oyente:
    """Estado de una conversación. Sin red: devuelve lo que hay que contar al navegador."""

    def __init__(self, cfg: VozConfig, detector: Callable[[np.ndarray], float],
                 reloj: Callable[[], float] = time.monotonic) -> None:
        self.cfg, self._detector, self._reloj = cfg, detector, reloj
        self._seg = voz.Segmentador(cfg.silencio_s)
        self.estado = "libre"
        self._hasta = 0.0
        self._atento = False

    def cambiar(self, estado: str, atento: bool) -> None:
        if self.estado == "hablando" and not self.cfg.interrumpir:
            self._seg.reiniciar()  # lo que tenga a medias es su propia voz
        self.estado = estado
        self._hasta = self._reloj() + self.cfg.conversacion_s if estado == "libre" and atento else 0.0

    def reiniciar(self) -> None:
        self._seg.reiniciar()

    def _abierta(self, momento: float) -> bool:
        return self.estado == "libre" and momento <= self._hasta

    def oir(self, bloque: np.ndarray) -> tuple[list[dict[str, Any]], tuple[np.ndarray, bool] | None]:
        """Avisos, y la frase recién acabada con si se dijo con la conversación abierta."""
        avisos: list[dict[str, Any]] = []
        frase = self._seg.meter(bloque, self._detector(bloque))
        if self.estado == "hablando":
            if not self.cfg.interrumpir:
                frase = None  # sería su propia voz
            elif self._seg.hablando_ms >= self.cfg.interrumpir_ms:
                avisos.append({"tipo": "interrumpe"})
                self.cambiar("libre", True)
        ahora = self._reloj()
        # Cuenta cuándo empezaste a hablar, no cuándo acabaste.
        abierta = self._abierta(ahora - len(frase) / voz.HZ) if frase is not None else False
        # A mitad de frase no se cierra: si empezaste a tiempo, sigue valiendo.
        atento = self._abierta(ahora) or (self._atento and self.estado == "libre" and self._seg.hablando_ms > 0)
        if atento != self._atento:
            self._atento = atento
            avisos.append({"tipo": "atento", "activo": atento})
        return avisos, (frase, abierta) if frase is not None else None


def interpretar(texto: str, abierta: bool, nombre: oido.Nombre = oido.Nombre.QUIZA) -> dict[str, Any] | None:
    """Qué hacer con lo transcrito. None: no iba con JARVIS."""
    orden = oido.orden(texto, nombre)
    if orden is None:
        if not abierta or not texto:
            return None
        orden = texto
    accion = "llamada" if not orden else "despedida" if voz.es_despedida(orden) else "orden"
    return {"tipo": "frase", "accion": accion, "texto": orden}


async def atender(ws: Any, cfg: VozConfig, guardia: Guardia, transcribir: Callable[[np.ndarray], str],
                  crear_detector: Callable[[], Callable[[np.ndarray], float]] = voz.DetectorVoz,
                  cada_s: float = 5.0, *,
                  escuchar: Callable[[np.ndarray], oido.Nombre] = lambda _: oido.Nombre.QUIZA,
                  ceder: Callable[[], str] = lambda: "") -> None:
    """Bucle de una conexión ya aceptada. Acaba cuando el navegador se va.

    `escuchar` descarta sin transcribir lo que no suena a «Jarvis»; `ceder` da el motivo para callarse, si lo hay.
    """
    oyente = Oyente(cfg, await asyncio.to_thread(crear_detector))
    frases: asyncio.Queue[tuple[np.ndarray, bool]] = asyncio.Queue(FRASES_EN_ESPERA)

    async def enviar(d: dict[str, Any]) -> None:
        await ws.send_text(json.dumps(d, ensure_ascii=False))

    async def transcribir_frases() -> None:
        while True:
            audio, abierta = await frases.get()
            nombre = oido.Nombre.QUIZA if abierta else await asyncio.to_thread(escuchar, audio)
            if nombre is oido.Nombre.NO:
                continue
            try:
                hecho = interpretar(await asyncio.to_thread(transcribir, audio), abierta, nombre)
            except Exception as exc:  # noqa: BLE001 - una frase perdida no corta la conversación
                log.warning("no se ha podido transcribir: %s", type(exc).__name__)
                await enviar({"tipo": "error", "texto": "No he podido entender esa frase"})
                continue
            if hecho:
                await enviar(hecho)

    trabajador = asyncio.create_task(transcribir_frases())
    motivo, pausa, revisar = "", "", 0.0
    try:
        await enviar({"tipo": "listo"})
        while (m := await ws.receive())["type"] != "websocket.disconnect":
            if trabajador.done():
                break  # el navegador ya no escucha
            if m.get("text") is not None:
                try:
                    d = json.loads(m["text"])
                    if d["estado"] not in ("libre", "ocupado", "hablando"):
                        raise ValueError
                    oyente.cambiar(d["estado"], d.get("atento") is True)
                except (ValueError, KeyError, TypeError):
                    return
                continue
            datos = m.get("bytes") or b""
            if len(datos) % BYTES_BLOQUE or len(datos) > MAX_MENSAJE:
                return
            if time.monotonic() >= revisar:
                revisar = time.monotonic() + cada_s
                e = guardia.ultimo()
                pausa = (e.motivo or "en pausa") if e.pausada else ""
            if (nuevo := pausa or ceder()) != motivo:
                motivo = nuevo
                oyente.reiniciar()
                await enviar({"tipo": "pausa", "motivo": motivo})
            if motivo:
                continue
            for bloque in np.frombuffer(datos, np.int16).reshape(-1, voz.BLOQUE):
                avisos, frase = oyente.oir(bloque)
                for a in avisos:
                    await enviar(a)
                if frase is not None:
                    if frases.full():
                        frases.get_nowait()  # con ruido continuo, mejor perder lo viejo que ir con retraso
                    frases.put_nowait(frase)
    finally:
        trabajador.cancel()


def anadir_rutas(router: Any, cfg: VozConfig, guardia: Guardia) -> None:
    from fastapi import Body, HTTPException, WebSocket, WebSocketDisconnect

    ventanas: set[int] = set()

    @router.get("/voz/timbre")
    def timbres() -> dict[str, Any]:
        return {"elegido": timbre.elegido(), "hay": [{"id": k, "nombre": t.nombre, "nota": t.nota} for k, t in timbre.TIMBRES.items()]}

    @router.post("/voz/timbre")
    def elegir(cual: str = Body(embed=True)) -> dict[str, Any]:
        try:
            timbre.elegir(cual)
        except ValueError as exc:
            raise HTTPException(400, "Esa voz no existe") from exc
        return timbres()

    async def escuchar(ws: WebSocket) -> None:
        await ws.accept()
        motor = getattr(ws.app.state, "speech_backend", None)
        if motor is None or not await asyncio.to_thread(motor.health):
            await ws.send_text(json.dumps({"tipo": "error", "texto": "El reconocimiento de voz no está disponible"}))
            await ws.close()
            return
        extra = {"hotwords": "Jarvis"} if getattr(motor, "supports_hotwords", False) else {}
        fondo = ws.query_params.get("fondo") == "1"
        if not fondo:
            ventanas.add(id(ws))
        try:
            await atender(ws, dataclasses.replace(cfg, interrumpir=False) if fondo else cfg, guardia,
                          lambda audio: motor.transcribe(voz.a_wav(audio), format="wav", language=None, **extra).text.strip(),
                          escuchar=oido.filtro(motor),
                          ceder=lambda: "te escucho en la ventana" if fondo and ventanas else "")
            await ws.close()
        except (WebSocketDisconnect, RuntimeError):
            pass  # se ha cerrado la ventana
        finally:
            ventanas.discard(id(ws))

    # Con `from __future__ import annotations`, FastAPI no resuelve un WebSocket importado dentro de la función.
    escuchar.__annotations__["ws"] = WebSocket
    router.websocket("/voz")(escuchar)
