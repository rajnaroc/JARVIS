"""Lo que pone a trabajar a un agente sin ser una hora: un archivo nuevo en una carpeta o una página que cambia.

Mirar no gasta ningún modelo. El agente solo trabaja si hay algo nuevo, y se le dice qué. Lo nuevo no se da por visto hasta que ha trabajado:
si el PC estaba apagado, en pausa o sin cupo gratis, sigue siendo nuevo la próxima vez.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jarvis_ext.agentes.navegador import NoAbre, Pagina, es_web
from jarvis_ext.agentes.perfil import propia, validas
from jarvis_ext.config import JarvisConfig
from jarvis_ext.permisos import marcar_ajeno

log = logging.getLogger(__name__)

CARPETA, WEB = "carpeta", "web"
CADA_CARPETA_S, MIN_WEB_S, CADA_WEB_S = 15.0, 900.0, 3600.0
MAX_DIA = 48  # veces que puede ponerse a trabajar así un agente en un día: dos agentes no pueden pasarse la pelota sin fin
SIN_TERMINAR = (".crdownload", ".part", ".partial", ".tmp", ".download", ".opdownload")
AGRUPA_S = 60.0  # si siguen llegando archivos, lo que se espera para dárselos juntos
MEMORIA, MAX_LINEAS = 20, 5000  # veces que se recuerda una línea sin volver a verla: muchas páginas van cambiando sus anuncios
FIJA = 3  # veces seguidas que ha estado una línea para que quitarla sea un cambio
FALLOS = 5
_REF = re.compile(r"\s*\[#\d+\]")
# «hace 5 minutos» y las horas cambian solas.
_PASA_EL_TIEMPO = re.compile(r"(?i)\bhace (?:un |una |unos |unas )?(?:\d+ )?(?:segundos?|minutos?|horas?|momentos?|instantes?)\b|\b\d+ ?(?:s|sec|seconds?|m|min|minutes?|h|hours?) ago\b"
                             r"|\bjust now\b|\b\d{1,2}:\d{2}(?::\d{2})?\b")


class NoVale(ValueError):
    """Eso no se puede vigilar. El texto es para el usuario."""


@dataclass(slots=True)
class Novedad:
    causa: str  # la primera línea la lee el usuario en la página; el resto es para el agente
    estado: dict[str, Any]  # lo que se da por visto cuando haya trabajado


class Vigias:
    def __init__(self, cfg: JarvisConfig, registro: Any, abrir: Callable[[str], Pagina], avisar: Callable[[str, str], None],
                 *, reloj: Callable[[], float] = time.monotonic) -> None:
        """`abrir` lee una página con el navegador de los agentes."""
        self._cfg, self._registro, self._abrir, self._avisar, self._reloj = cfg, registro, abrir, avisar, reloj
        self._antes: dict[str, dict[str, tuple[int, int]]] = {}  # cómo estaba cada archivo la última vez que se miró
        self._llegan: dict[str, float] = {}
        self._fallos: dict[str, int] = {}
        self._candado = threading.Lock()

    def comprobar(self, tipo: str, valor: Any, nombre_propia: str = "") -> str:
        """Lo que se guarda como `schedule_value`. NoVale si no se puede vigilar."""
        valor = str(valor or "").strip()
        if tipo == WEB:
            if not es_web(valor):
                raise NoVale("Escribe la dirección completa de la página, con https://")
            return valor
        carpetas = validas([valor], self._cfg)
        if not carpetas:
            raise NoVale("Esa carpeta no existe o JARVIS no puede leerla (rutas_lectura en jarvis.toml)")
        if nombre_propia and carpetas[0] == propia(nombre_propia, self._cfg).resolve():
            raise NoVale("Esa es la carpeta donde guarda él: se pondría en marcha a sí mismo sin parar. Elige otra.")
        return str(carpetas[0])

    def mirar(self, id_: str, nombre: str, tipo: str, valor: str) -> Novedad | None:
        """Si hay algo nuevo. La primera vez solo apunta lo que hay."""
        clave = f"{tipo}|{valor}"
        antes = self._registro.vigia(id_, clave)
        try:
            novedad, estado = (self._carpeta if tipo == CARPETA else self._web)(id_, valor, antes)
        except (NoAbre, OSError) as exc:
            self._fallo(id_, nombre, valor, exc)
            return None
        self._fallos.pop(id_, None)
        if novedad is None and estado is not None:
            self._registro.poner_vigia(id_, clave, estado)
        return novedad

    def visto(self, id_: str, tipo: str, valor: str, novedad: Novedad, suyos: Iterable[str] = ()) -> None:
        """Ha trabajado con ello. `suyos`: los archivos que ha dejado él, que no son nuevos."""
        estado = novedad.estado
        if tipo == CARPETA:
            estado = {"vistos": sorted({*estado["vistos"], *(Path(f).name for f in suyos if Path(f).parent == Path(valor))})}
        self._registro.poner_vigia(id_, f"{tipo}|{valor}", estado)

    def _fallo(self, id_: str, nombre: str, valor: str, exc: Exception) -> None:
        self._fallos[id_] = n = self._fallos.get(id_, 0) + 1
        log.info("no se puede mirar %s (%d): %s", valor, n, exc)
        if n == FALLOS:
            self._avisar(nombre, f"No puedo mirar {valor}: {exc} Lo sigo intentando.")

    # ── Una carpeta ──

    def _carpeta(self, id_: str, valor: str, antes: dict[str, Any] | None) -> tuple[Novedad | None, dict[str, Any] | None]:
        if not validas([valor], self._cfg):
            raise NoAbre("La carpeta no está.")
        ahora = {}
        for f in Path(valor).iterdir():
            if f.is_file() and not f.name.startswith((".", "~$")) and f.suffix.casefold() not in SIN_TERMINAR and f.name.casefold() not in ("desktop.ini", "thumbs.db"):
                s = f.stat()
                ahora[f.name] = (s.st_size, s.st_mtime_ns)
        previos, self._antes[id_] = self._antes.get(id_, {}), ahora
        if antes is None:
            return None, {"vistos": sorted(ahora)}
        vistos = set(antes["vistos"])
        nuevos = [n for n in ahora if n not in vistos]
        listos = [n for n in nuevos if previos.get(n) == ahora[n]]  # el que sigue creciendo se está copiando
        if not listos:
            self._llegan.pop(id_, None)
            # Los que ya no están se olvidan: si vuelve a aparecer uno con ese nombre, es nuevo.
            return None, {"vistos": sorted(vistos & ahora.keys())} if vistos - ahora.keys() else None
        if len(listos) < len(nuevos) and self._reloj() - self._llegan.setdefault(id_, self._reloj()) < AGRUPA_S:
            return None, None
        self._llegan.pop(id_, None)
        lista = "\n".join(f"- {n} ({_peso(ahora[n][0])})" for n in listos[:50]) + (f"\n- y {len(listos) - 50} más" if len(listos) > 50 else "")
        llega = f"Ha llegado {listos[0]}" if len(listos) == 1 else f"Han llegado {len(listos)} archivos"
        return Novedad(f"{llega}.\nPor eso trabajas ahora. Archivos nuevos en {valor}:\n{lista}",
                       {"vistos": sorted((vistos & ahora.keys()) | set(listos))}), None

    # ── Una página ──

    def _web(self, id_: str, valor: str, antes: dict[str, Any] | None) -> tuple[Novedad | None, dict[str, Any] | None]:
        lineas = self._lineas(valor)
        if antes is None:
            return None, _recordar({}, lineas, 1)
        memoria, vez = antes["lineas"], antes["vez"] + 1
        nuevas, quitadas = _cambios(memoria, lineas)
        if nuevas or quitadas:
            # Otra lectura: lo que cambia cada vez que se abre (anuncios, «te puede interesar»…) no es una novedad.
            otra = self._lineas(valor)
            n2, q2 = _cambios(memoria, otra)
            nuevas, quitadas = [x for x in nuevas if x in n2], [x for x in quitadas if x in q2]
            lineas = {**lineas, **otra}
        estado = _recordar(memoria, lineas, vez)
        if not nuevas and not quitadas:
            return None, estado
        cambio = "\n".join((*(["Ahora pone:", *_recorte(nuevas)] if nuevas else []), *(["Ya no pone:", *_recorte(quitadas)] if quitadas else [])))
        return Novedad(f"Ha cambiado la página.\nPor eso trabajas ahora. Lo que ha cambiado en {valor}:\n{marcar_ajeno('la página', cambio)}", estado), None

    def _lineas(self, url: str) -> dict[str, str]:
        """Cada línea, por cómo queda sin lo que cambia solo."""
        p = self._abrir(url)
        if p.aviso:
            raise NoAbre(p.aviso.strip("()"))
        salida = {}
        for linea in p.texto.splitlines():
            limpia = " ".join(_REF.sub("", linea).split())
            clave = " ".join(_PASA_EL_TIEMPO.sub("", limpia).split())[:500]
            if re.search(r"\w", clave):
                salida.setdefault(clave, limpia)
        if not salida:
            raise NoAbre("La página ha salido vacía.")
        return salida


def _cambios(memoria: dict[str, list[int]], lineas: dict[str, str]) -> tuple[list[str], list[str]]:
    return ([texto for clave, texto in lineas.items() if clave not in memoria],
            [clave for clave, (_, seguidas) in memoria.items() if seguidas >= FIJA and clave not in lineas])


def _recordar(memoria: dict[str, list[int]], lineas: Iterable[str], vez: int) -> dict[str, Any]:
    """De cada línea, la última vez que se vio y cuántas seguidas lleva."""
    nueva = {k: [u, 0] for k, (u, _) in memoria.items() if k not in lineas and vez - u <= MEMORIA}
    nueva |= {k: [vez, memoria[k][1] + 1 if k in memoria else 1] for k in lineas}
    return {"vez": vez, "lineas": dict(sorted(nueva.items(), key=lambda x: -x[1][0])[:MAX_LINEAS])}


def _recorte(lineas: list[str]) -> list[str]:
    return [f"- {x[:300]}" for x in lineas[:40]] + ([f"- (y {len(lineas) - 40} líneas más)"] if len(lineas) > 40 else [])


def _peso(n: int) -> str:
    return f"{n / 1024**2:.1f} MB" if n >= 1024**2 else f"{max(1, round(n / 1024))} KB"
