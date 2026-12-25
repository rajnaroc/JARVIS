"""Las aplicaciones con servidor propio: de quién es un puerto, y volver a ponerlas en marcha para que las veas.

Mientras la hace, el servidor lo lanza el modelo con tu permiso, y se cierra con OpenCode. Para verla otro día se lanza aquí con la misma
orden, y solo cuando lo pides tú desde la página, con la orden delante.
"""

from __future__ import annotations

import ipaddress
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from jarvis_ext.programar import motor
from jarvis_ext.programar.trabajo import Trabajo
from jarvis_ext.programar.vista import SinWeb

ESPERA_S = 25.0


def quien_escucha(puerto: int) -> dict[int, bool]:
    """Los programas que contestan en ese puerto, y si lo hacen para toda la red o solo para este PC."""
    import psutil

    quien: dict[int, bool] = {}
    for c in psutil.net_connections(kind="tcp"):
        if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == puerto:
            pid = c.pid or 0
            quien[pid] = quien.get(pid, False) or not ipaddress.ip_address(c.laddr.ip).is_loopback
    return quien


@dataclass(slots=True)
class _Abierto:
    trabajo: Trabajo
    programas: list[tuple[str, subprocess.Popen[bytes]]] = field(default_factory=list)

    def sigue(self) -> bool:
        return any(p.poll() is None for _, p in self.programas)


class Servidores:
    """Los que has puesto en marcha tú, por proyecto. Se cierran al decirlo, al volver a trabajar en el proyecto o al cerrar JARVIS."""

    def __init__(self, casa: Path) -> None:
        self._casa = casa
        self._candado = threading.Lock()
        self._abiertos: dict[Path, _Abierto] = {}

    def de_quien(self, pid: int) -> Path | None:
        """El proyecto que ha puesto en marcha ese programa."""
        return next((p for p, a in list(self._abiertos.items()) if a.trabajo.tiene(pid)), None)

    def en_marcha(self) -> list[tuple[Path, str]]:
        return [(p, orden) for p, a in list(self._abiertos.items()) for orden, programa in list(a.programas) if programa.poll() is None]

    def abrir(self, proyecto: Path, ordenes: list[tuple[str, Path]], puerto: int) -> None:
        """Las lanza y espera a que contesten en ese puerto."""
        bash = motor.terminal()
        if bash is None:
            raise SinWeb("No encuentro la terminal de Git, que es con la que se pone en marcha")
        self.cerrar(proyecto)
        self._casa.mkdir(parents=True, exist_ok=True)
        registro = self._casa / f"servidor-{proyecto.name}.log"
        a = _Abierto(Trabajo())
        with self._candado:
            self._abiertos[proyecto] = a
        try:
            with open(registro, "wb") as salida:
                for orden, donde in ordenes:
                    a.programas.append((orden, a.trabajo.lanzar([bash, "-c", orden], cwd=donde, env=motor.entorno_limpio(), stdin=subprocess.DEVNULL,
                                                                stdout=salida, stderr=subprocess.STDOUT)))
            limite = time.monotonic() + ESPERA_S
            while a.sigue() and time.monotonic() < limite:
                if pids := quien_escucha(puerto):
                    if all(a.trabajo.tiene(p) for p in pids):
                        return
                    break
                time.sleep(0.2)
            dicho = _lo_ultimo(registro.read_text("utf-8", "replace"))
        except OSError as exc:
            dicho = str(exc)
        a.trabajo.cerrar()
        with self._candado:
            if self._abiertos.get(proyecto) is a:
                del self._abiertos[proyecto]
        raise SinWeb("Su servidor no ha arrancado." + (f" Esto es lo que ha dicho:\n{dicho}" if dicho else ""))

    def cerrar(self, proyecto: Path | None = None) -> None:
        """El de un proyecto, o todos."""
        with self._candado:
            for p in [proyecto] if proyecto else list(self._abiertos):
                if a := self._abiertos.pop(p, None):
                    a.trabajo.cerrar()


def _lo_ultimo(texto: str, largo: int = 600) -> str:
    """El final de lo que ha escrito, sin la lista de llamadas que Node pone después del error."""
    return "\n".join(linea for linea in texto.splitlines() if not re.match(r"\s+at ", linea)).strip()[-largo:]
