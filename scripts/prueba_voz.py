"""Prueba real de la voz sin micrófono: Piper hace de usuario y «Jarvis» lo oye como si fuera el micrófono, a velocidad real.
Es lo mismo que usa el icono con la ventana cerrada (fondo.py): servidor, oído, modelos y voces de verdad.

    python scripts/prueba_voz.py            # con `jarvisx serve` en marcha
    python scripts/prueba_voz.py --aparte   # arranca otro servidor en el 8011, con datos temporales

No suena nada: el altavoz es falso, pero tarda lo mismo que uno de verdad.
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import psutil

from jarvis_ext import fondo, voz
from jarvis_ext.config import VozConfig

T0 = time.monotonic()


def memoria(pid: int) -> int:
    return round(psutil.Process(pid).memory_info().rss / 2**20) if pid else 0


def duenio(url: str) -> int:
    """El proceso que atiende en ese puerto."""
    puerto = int(url.rsplit(":", 1)[1])
    return next((c.pid or 0 for c in psutil.net_connections("tcp") if c.status == "LISTEN" and c.laddr.port == puerto), 0)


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


def main(url: str) -> int:
    cfg = VozConfig(servidor=url)
    servidor = voz.Servidor(url)
    servidor.comprobar()
    salida: list[tuple[float, str]] = []
    estados: list[str] = []
    contestando = threading.Event()
    fondo.contar = lambda estado, texto="": (estados.append(estado), print(f"{ahora():6.1f} s  [{estado}] {texto}", flush=True))  # type: ignore[assignment]

    class Sonora(voz.Conversacion):
        """La de verdad, apuntando lo que dice."""

        def __init__(self, *a: object, **k: object) -> None:
            super().__init__(*a, **{**k, "mostrar": lambda t: (salida.append((ahora(), t)), print(f"{ahora():6.1f} s  {t}", flush=True))})  # type: ignore[arg-type]

        def hacer(self, accion: str, texto: str, mio: int) -> None:
            contestando.set()
            try:
                super().hacer(accion, texto, mio)
            finally:
                contestando.clear()

    voz.Conversacion = Sonora  # type: ignore[misc]
    microfono: queue.Queue[np.ndarray] = queue.Queue()

    def hablar(texto: str) -> float:
        """Encola la frase y devuelve el momento en que acaba de oírse."""
        audio, hz = servidor.sintetizar(texto, "natural")  # el usuario no habla con la voz de JARVIS
        n = int(len(audio) * voz.HZ / hz)
        audio = np.interp(np.arange(n) * hz / voz.HZ, np.arange(len(audio)), audio).astype(np.int16)
        for b in np.pad(audio, (0, -len(audio) % voz.BLOQUE)).reshape(-1, voz.BLOQUE):
            microfono.put(b)
        return ahora() + n / voz.HZ

    ruido = np.random.default_rng(1)

    def bloques(parar: Callable[[], bool]) -> Iterator[np.ndarray]:
        siguiente = time.monotonic()
        while not parar():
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

    casos: list[bool] = []

    def preguntar(nombre: str, frase: str, quiero: tuple[str, ...], espera_s: float = 25) -> None:
        """Bien si alguna respuesta lleva una de las palabras de `quiero`. Sin ninguna: no tiene que decir nada."""
        n, fin = len(salida), hablar(frase)
        dicho = lambda: [(t, x) for t, x in salida[n:] if x.startswith("JARVIS:")]  # noqa: E731
        if quiero:
            bien = esperar(lambda: any(q in x.lower() for _, x in dicho() for q in quiero), espera_s)
        else:
            time.sleep(fin - ahora() + 4)
            bien = len(salida) == n
        casos.append(bien)
        tarda = f"empieza a los {dicho()[0][0] - fin:.1f} s" if dicho() else ""
        print(f"{'BIEN' if bien else 'MAL '}  {nombre}  {tarda}", flush=True)
        esperar(lambda: not contestando.is_set(), 20)  # con la ventana cerrada no se le puede hablar encima
        time.sleep(0.5)

    cerrar = threading.Event()
    hilo = threading.Thread(target=fondo.atender, args=(cfg, cerrar, lambda: None), kwargs={"altavoz": AltavozMudo(), "micro": bloques})
    hilo.start()
    try:
        if not esperar(lambda: "escuchando" in estados, 60):
            print("no ha llegado a escuchar")
            return 1
        preguntar("no reacciona si no lo llaman", "Esta tarde voy a jugar a las cartas con unos amigos.", ())
        preguntar("una orden corta, sin modelo", "Jarvis, ¿qué día es hoy?", ("diciembre", "enero"))
        preguntar("contesta al llamarlo", "Jarvis, ¿cuál es la capital de Italia?", ("roma",))
        preguntar("sigue la conversación sin el nombre", "¿Y cuál es la capital de Portugal?", ("lisboa",))
        preguntar("solo el nombre", "Jarvis.", ("dime",))  # con exclamaciones, Piper lo dice tan raro que se oye «Cantanis»
        preguntar("se despide", "Eso es todo, gracias.", ("hasta luego",))
        preguntar("y deja de atender", "¿Cuánta memoria libre tiene el ordenador?", ())
    finally:
        cerrar.set()
        hilo.join(10)
    print("micrófono cerrado:", not hilo.is_alive())
    print(f"memoria: {memoria(os.getpid())} MB quien escucha y {memoria(duenio(url))} MB el servidor")
    print(f"{sum(casos)} de {len(casos)} bien")
    return 0 if all(casos) and len(casos) == 7 else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--servidor"]:
        from jarvis_ext import cli, piper

        voces = Path.home() / ".openjarvis" / "voz"  # las voces ya descargadas; lo demás, en la carpeta temporal
        piper.carpeta_voces = lambda: voces
        cli.main(["serve", "--port", "8011"])
    elif "--aparte" in sys.argv:
        from prueba_imagenes import URL, servidor as aparte

        with aparte(__file__, "voz"):
            raise SystemExit(main(URL))
    else:
        raise SystemExit(main("http://127.0.0.1:8000"))
