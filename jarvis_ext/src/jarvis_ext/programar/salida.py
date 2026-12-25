"""Lo que no debe salir hacia un modelo de Internet.

Impedir que se lean los archivos de contraseñas no basta: una búsqueda en el proyecto o la salida de un programa también pueden
enseñarlas. Todo lo que sale hacia el modelo pasa por aquí, y se tapan:

- los valores que hay en los archivos de contraseñas del proyecto, aparezcan donde aparezcan
- los trozos de una búsqueda que vienen de uno de esos archivos
- lo que tiene forma de clave conocida (OpenAI, Google, AWS, GitHub, Slack…) y las claves privadas

No se detecta una contraseña que un programa imprima cambiada (cifrada, al revés…) ni la que esté escrita en medio del código.
"""

from __future__ import annotations

import collections
import functools
import json
import os
import re
import time
from collections.abc import Iterable
from pathlib import Path, PureWindowsPath
from typing import Any

from jarvis_ext.programar import reglas

TAPADO = "[oculto]"
# Dependencias, lo generado y datos: miles de archivos y ninguno tuyo.
SIN_MIRAR = frozenset({"node_modules", ".git", ".venv", "venv", "__pycache__", "dist", "build", "target", ".next", ".cache",
                       ".turbo", "vendor", "coverage"})
_CLAVES = re.compile(
    r"sk-[\w-]{20,}|AKIA[0-9A-Z]{16}|(?:gh[posru]|github_pat)_\w{30,}|AIza[\w-]{30,}|xox[abprs]-[\w-]{10,}|glpat-[\w-]{18,}"
    r"|[sr]k_live_\w{20,}|eyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL)
_CONEXION = re.compile(r"(\b[a-z][a-z0-9+.-]*://[^\s:/@\"']+:)[^\s@/\"']{3,}(?=@)", re.IGNORECASE)
_ASIGNA = re.compile(r"""^\s*(?:export\s+)?([\w.-]+)\s*[=:]\s*(.+?)\s*$""")
# Un nombre así anuncia una contraseña. Con los demás, el valor tiene que parecerlo: `NOMBRE=tienda` no puede tapar cada «tienda».
_NOMBRES = re.compile(r"(?i)key|token|secret|pass|pwd|clave|contrase|credential|credencial|auth|private|dsn|salt|cookie|session|pin\b")
_CORRIENTE = re.compile(r"(?i)true|false|null|none|localhost|development|production|\d{1,5}|https?://(?:localhost|127\.0\.0\.1)\S*")
_MAX_ARCHIVO, _MIN_LARGO = 64 * 1024, 6


@functools.lru_cache(maxsize=20_000)
def _nombre_secreto(nombre: str) -> bool:
    return reglas.es_secreto(Path("x") / nombre)


def buscar_secretos(proyecto: Path, plazo_s: float = 0.8) -> list[Path]:
    """Archivos con aspecto de contraseñas, empezando por los de arriba. Se para al acabar el plazo."""
    limite, hallados, cola = time.monotonic() + plazo_s, [], collections.deque([str(proyecto)])
    while cola and time.monotonic() < limite:
        try:
            with os.scandir(cola.popleft()) as entradas:
                for e in entradas:
                    if e.is_symlink() or e.is_junction():
                        continue
                    if e.is_dir(follow_symlinks=False):
                        if e.name.casefold() not in SIN_MIRAR:
                            cola.append(e.path)
                    elif _nombre_secreto(e.name):
                        hallados.append(Path(e.path))
        except OSError:
            continue
    return hallados


def valores(texto: str) -> set[str]:
    """Las contraseñas de un archivo: «NOMBRE=valor», un JSON o una por línea."""
    try:
        d = json.loads(texto)
    except ValueError:
        d = None
    if isinstance(d, (dict, list)):
        pares = list(_textos(d))
    else:
        lineas = [x for x in texto.splitlines() if x.strip() and not x.lstrip().startswith("#")]
        pares = [(m[1], _sin_comillas(m[2])) if (m := _ASIGNA.match(x)) else ("", x.strip()) for x in lineas]
    return {v for nombre, v in pares if _parece(nombre, v)}


def _parece(nombre: str, valor: str) -> bool:
    if len(valor) < _MIN_LARGO or _CORRIENTE.fullmatch(valor):
        return False
    if _NOMBRES.search(nombre):
        return True
    # Sin espacios, y con letras y números mezclados o muy largo: una clave, no una palabra.
    return " " not in valor and ((len(valor) >= 10 and bool(re.search(r"\d", valor)) and bool(re.search(r"[A-Za-z]", valor)))
                                 or len(valor) >= 32)


def _sin_comillas(x: str) -> str:
    if x[:1] in ("'", '"', "`") and (fin := x.find(x[0], 1)) > 0:
        return x[1:fin].strip()
    return re.split(r"\s+#", x, maxsplit=1)[0].strip()


def _textos(d: Any, nombre: str = "") -> Iterable[tuple[str, str]]:
    if isinstance(d, str):
        yield nombre, d
    elif isinstance(d, dict):
        for k, v in d.items():
            yield from _textos(v, str(k))
    elif isinstance(d, list):
        for v in d:
            yield from _textos(v, nombre)


class Tapador:
    """Tapa las contraseñas de un proyecto.

    Mira qué archivos hay cada vez que sale algo, porque un programa puede acabar de crear uno. Después descansa 20 veces lo que haya
    tardado: en un proyecto normal no se nota (milisegundos) y en uno enorme no gasta más del 5 % del tiempo.
    """

    def __init__(self, proyecto: Path, *, descanso: float = 20.0) -> None:
        self.proyecto, self._descanso, self._hasta = proyecto, descanso, 0.0
        self._valores: re.Pattern[str] | None = None

    def _mirar(self) -> None:
        empieza = time.monotonic()
        if empieza < self._hasta:
            return
        todos: set[str] = set()
        for f in buscar_secretos(self.proyecto):
            try:
                if f.stat().st_size <= _MAX_ARCHIVO:
                    todos |= valores(f.read_text("utf-8", "replace"))
            except OSError:
                continue
        # Dentro de un JSON, las comillas y los acentos van escritos de otra forma.
        todos |= {json.dumps(v, ensure_ascii=a)[1:-1] for v in todos for a in (True, False)}
        self._valores = re.compile("|".join(re.escape(v) for v in sorted(todos, key=len, reverse=True))) if todos else None
        self._hasta = time.monotonic() + self._descanso * (time.monotonic() - empieza)

    def limpiar(self, dato: Any) -> Any:
        """El mismo mensaje, sin contraseñas."""
        self._mirar()
        return self._limpiar(dato)

    def _limpiar(self, d: Any) -> Any:
        if isinstance(d, str):
            return self._texto(d)
        if isinstance(d, dict):
            return {k: self._limpiar(v) for k, v in d.items()}
        return [self._limpiar(v) for v in d] if isinstance(d, list) else d

    def _texto(self, t: str) -> str:
        t = _busqueda(t)
        if self._valores is not None:
            t = self._valores.sub(TAPADO, t)
        return _CONEXION.sub(rf"\g<1>{TAPADO}", _CLAVES.sub(TAPADO, t))


_ARCHIVO = re.compile(r"^(?P<ruta>[A-Za-z]:[\\/][^\n:*?\"<>|]*):\s*$")
_LINEA = re.compile(r"^(\s*Line \d+: ).*$")


def _busqueda(t: str) -> str:
    """Una búsqueda sale como «ruta:» y debajo «  Line 3: …». Se tapan las líneas de los archivos de contraseñas."""
    if "Line " not in t:
        return t
    fuera, secreto = [], False
    for linea in t.split("\n"):
        if m := _ARCHIVO.match(linea):
            secreto = _nombre_secreto(PureWindowsPath(m["ruta"]).name)
        elif secreto and (m := _LINEA.match(linea)):
            linea = m[1] + TAPADO
        fuera.append(linea)
    return "\n".join(fuera)
