"""Prueba real de la voz (fase 6) sin micrófono: Piper hace de usuario y el bucle de `jarvisx voz`
lo oye como si fuera el micrófono, a velocidad real. Necesita `jarvisx serve` en marcha.

    python scripts/prueba_voz.py

No suena nada: el altavoz es falso, pero tarda lo mismo que uno de verdad.
"""

from __future__ import annotations

import queue
import sys
import threading
import time
from collections.abc import Callable, Iterator

import numpy as np

from jarvis_ext import voz
from jarvis_ext.config import VozConfig

T0 = time.monotonic()


def ahora() -> float:
    return time.monotonic() - T0


class AltavozMudo:
    def decir(self, audio: np.ndarray, hz: int, seguir: Callable[[], bool]) -> bool:
        fin = time.monotonic() + len(audio) / hz
        while time.monotonic() < fin:
            if not seguir():
                return False
            time.sleep(0.02)
        return True


def main() -> None:
    cfg = VozConfig()
    servidor = voz.Servidor(cfg.servidor)
    servidor.comprobar()
    salida: list[tuple[float, str]] = []

    def mostrar(texto: str) -> None:
        salida.append((ahora(), texto))
        print(f"{ahora():6.1f} s  {texto}", flush=True)

    conv = voz.Conversacion(cfg, servidor, AltavozMudo(), "qwen3.5:9b", mostrar)
    microfono: queue.Queue[np.ndarray] = queue.Queue()

    def hablar(texto: str) -> float:
        """Encola la frase y devuelve el momento en que acaba de oírse."""
        audio, hz = servidor.sintetizar(texto)
        n = int(len(audio) * voz.HZ / hz)
        audio = np.interp(np.arange(n) * hz / voz.HZ, np.arange(len(audio)), audio).astype(np.int16)
        audio = np.pad(audio, (0, -len(audio) % voz.BLOQUE))
        for b in audio.reshape(-1, voz.BLOQUE):
            microfono.put(b)
        return ahora() + n / voz.HZ

    fin = threading.Event()
    ruido = np.random.default_rng(1)

    def bloques() -> Iterator[np.ndarray]:
        siguiente = time.monotonic()
        while not fin.is_set():
            siguiente += voz.BLOQUE / voz.HZ
            time.sleep(max(0.0, siguiente - time.monotonic()))
            try:
                yield microfono.get_nowait()
            except queue.Empty:
                yield ruido.integers(-30, 30, voz.BLOQUE, dtype=np.int16)

    def esperar(condicion: Callable[[], bool], s: float) -> bool:
        limite = time.monotonic() + s
        while time.monotonic() < limite:
            if condicion():
                return True
            time.sleep(0.05)
        return False

    casos: list[tuple[str, bool]] = []

    def caso(nombre: str, bien: bool) -> None:
        casos.append((nombre, bien))
        print(f"{'OK ' if bien else 'MAL'}  {nombre}", flush=True)

    def respuestas(desde: int) -> list[tuple[float, str]]:
        return [x for x in salida[desde:] if x[1].startswith("JARVIS:")]

    def libre() -> bool:
        return conv.estado is not voz.Estado.RESPONDIENDO and not conv.hablando.is_set()

    def guion() -> None:
        try:
            time.sleep(1)
            n = len(salida)
            hablar("Esta tarde voy a jugar a las cartas con unos amigos.")
            time.sleep(9)
            caso("no reacciona si no lo llaman", len(salida) == n)

            t = hablar("Jarvis, ¿cuánto es doce por doce?")
            bien = esperar(lambda: bool(respuestas(n)), 120)
            caso("contesta al llamarlo", bien and esperar(lambda: any("144" in r for _, r in respuestas(n)), 3))
            if bien:
                print(f"     primera palabra a los {respuestas(n)[0][0] - t:.1f} s de acabar de hablar")
            esperar(libre, 30)
            time.sleep(1)

            n = len(salida)
            t = hablar("¿Y si le sumas diez?")
            caso("sigue la conversación sin el nombre",
                 esperar(lambda: any("154" in r for _, r in respuestas(n)), 60))
            if respuestas(n):
                print(f"     primera palabra a los {respuestas(n)[0][0] - t:.1f} s de acabar de hablar")
            esperar(libre, 30)
            time.sleep(1)

            n = len(salida)
            hablar("Jarvis, explícame con cinco frases qué es una tarjeta gráfica.")
            esperar(conv.hablando.is_set, 60)
            time.sleep(1)
            t = ahora()
            hablar("Eso es todo, gracias.")
            corta = esperar(lambda: any(x[1] == "(interrumpido)" for x in salida[n:]), 10)
            caso("se calla al hablarle encima", corta)
            if corta:
                print(f"     tarda {next(x[0] for x in salida[n:] if x[1] == '(interrumpido)') - t:.1f} s en callarse")
            caso("se despide y deja de atender",
                 esperar(lambda: any("Hasta luego" in r for _, r in respuestas(n)), 20)
                 and esperar(lambda: conv.estado is voz.Estado.DORMIDO, 5))
        finally:
            fin.set()

    hilo = threading.Thread(target=guion)
    hilo.start()
    voz.escuchar(conv, bloques(), voz.DetectorVoz(), servidor.pausa)
    hilo.join()
    print(f"{sum(b for _, b in casos)} de {len(casos)}")
    sys.exit(0 if len(casos) == 5 and all(b for _, b in casos) else 1)


if __name__ == "__main__":
    main()
