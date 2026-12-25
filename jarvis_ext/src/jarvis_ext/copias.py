"""Copias de seguridad: `jarvisx copia`.

Cada copia es un zip con lo que no se puede volver a descargar: memoria, tareas, registro, identidad, conversaciones de
la ventana de JARVIS y el código propio con todo su historial. Quedan fuera los modelos, las voces y los
dispositivos vinculados: restaurar una copia vieja volvería a dar acceso a un móvil revocado.

La copia se comprueba antes de darla por buena. Al restaurar se guarda primero lo que hay.
"""

from __future__ import annotations

import datetime as dt
import logging
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import zipfile
from contextlib import closing
from pathlib import Path

from jarvis_ext import config as jconfig

log = logging.getLogger(__name__)

_SIN_CONSOLA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_FORMATO = "%Y%m%d-%H%M%S"
CHATS = Path("ventana") / "Default" / "Local Storage" / "leveldb"
TEXTOS = ("SOUL.md", "config.toml", "memory_facts.jsonl", "conexiones.json", "voz.json")  # las claves no van
# Restaurar una copia vieja no puede devolver el acceso a un móvil revocado ni los avisos a uno que los había apagado. Y las
# aprobaciones viejas no valen para nada: las decisiones quedan en audit.db. Los encargos de «Programar» no sirven sin las
# conversaciones y las copias para deshacer que OpenCode guarda aparte: se quedan juntos en este ordenador.
EXCLUIDAS = frozenset({"dispositivos.db", "push.db", "approvals.db", "programar.db"})
_candado = threading.Lock()


class ErrorCopia(RuntimeError):
    """El mensaje es para el usuario."""


def datos() -> Path:
    from openjarvis.core.paths import get_config_dir

    return get_config_dir()


def listar(carpeta: Path) -> list[Path]:
    """De la más antigua a la más nueva."""
    return sorted(p for p in carpeta.glob("jarvis-*.zip") if _fecha(p))


def _fecha(copia: Path) -> dt.datetime | None:
    try:
        return dt.datetime.strptime(copia.stem.removeprefix("jarvis-"), _FORMATO)
    except ValueError:
        return None


def toca(carpeta: Path, cada_h: float) -> bool:
    copias = listar(carpeta)
    ultima = _fecha(copias[-1]) if copias else None
    return ultima is None or not dt.timedelta(0) <= dt.datetime.now() - ultima < dt.timedelta(hours=cada_h)


def crear(carpeta: Path, *, conservar: int = 14, origen: Path | None = None, prefijo: str = "jarvis") -> Path:
    """Crea y comprueba una copia. `conservar=0` no borra las antiguas."""
    origen = origen or datos()
    if not Path(carpeta.anchor).exists():
        raise ErrorCopia(f"No encuentro el disco {carpeta.anchor} de las copias")
    with _candado, tempfile.TemporaryDirectory(prefix="jarvis-copia-") as t:
        tmp = Path(t)
        for db in sorted(origen.glob("*.db")):
            if db.name not in EXCLUIDAS:
                _copiar_db(db, tmp / "datos" / db.name)
        for nombre in TEXTOS:
            if (origen / nombre).is_file():
                _copiar(origen / nombre, tmp / "datos" / nombre)
        if (origen / CHATS).is_dir():
            for f in (origen / CHATS).iterdir():
                if f.is_file() and f.name != "LOCK":
                    _copiar(f, tmp / "datos" / CHATS / f.name)
        _copiar_codigo(tmp)
        carpeta.mkdir(parents=True, exist_ok=True)
        final = carpeta / f"{prefijo}-{dt.datetime.now():{_FORMATO}}.zip"
        a_medias = final.with_suffix(".tmp")
        try:
            with zipfile.ZipFile(a_medias, "w", zipfile.ZIP_DEFLATED) as z:
                for f in sorted(tmp.rglob("*")):
                    if f.is_file():
                        z.write(f, f.relative_to(tmp).as_posix())
            comprobar(a_medias)
            a_medias.replace(final)
        finally:
            a_medias.unlink(missing_ok=True)
    if conservar > 0:
        for vieja in listar(carpeta)[:-conservar]:
            vieja.unlink()
    return final


def _copiar(origen: Path, destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(origen, destino)


def _copiar_db(origen: Path, destino: Path) -> None:
    """Con la API de SQLite: vale con JARVIS en marcha y recoge lo que aún está en el -wal."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(origen, timeout=30)) as a, closing(sqlite3.connect(destino)) as b:
        a.backup(b)
        b.execute("PRAGMA journal_mode=DELETE")


def _copiar_codigo(tmp: Path) -> None:
    raiz = jconfig.raiz()
    for f in (raiz / "config").glob("*.toml"):  # puede haber cambios sin commit
        _copiar(f, tmp / "config" / f.name)
    if not (raiz / ".git").exists():
        return
    try:
        r = subprocess.run(["git", "-C", str(raiz), "bundle", "create", str(tmp / "jarvis.bundle"), "--all"],
                           capture_output=True, encoding="utf-8", errors="replace", creationflags=_SIN_CONSOLA, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ErrorCopia(f"No se ha podido copiar el código: {exc}") from exc
    if r.returncode != 0:
        raise ErrorCopia(f"No se ha podido copiar el código: {r.stderr.strip()[:300]}")


def comprobar(copia: Path) -> list[str]:
    """Lee la copia entera y abre cada base de datos. Devuelve lo que contiene."""
    with tempfile.TemporaryDirectory(prefix="jarvis-comprobar-") as t:
        return [f.relative_to(t).as_posix() for f in _extraer(copia, Path(t))]


def _extraer(copia: Path, destino: Path) -> list[Path]:
    try:
        with zipfile.ZipFile(copia) as z:
            for nombre in z.namelist():
                if not (destino / nombre).resolve().is_relative_to(destino.resolve()):
                    raise ErrorCopia(f"{copia.name} no es una copia de JARVIS")
            z.extractall(destino)  # comprueba el CRC de cada archivo
    except (OSError, zipfile.BadZipFile) as exc:
        raise ErrorCopia(f"{copia.name} está dañada: {exc}") from exc
    for db in (destino / "datos").glob("*.db"):
        try:
            with closing(sqlite3.connect(db)) as c:
                bien = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        except sqlite3.DatabaseError:
            bien = False
        if not bien:
            raise ErrorCopia(f"{copia.name} está dañada: {db.name}")
    archivos = sorted(f for f in destino.rglob("*") if f.is_file())
    if not any(f.is_relative_to(destino / "datos") for f in archivos):
        raise ErrorCopia(f"{copia.name} no es una copia de JARVIS")
    return archivos


def restaurar(copia: Path, carpeta: Path, *, destino: Path | None = None) -> Path | None:
    """Pone los datos de la copia. Devuelve la copia de lo que había. JARVIS tiene que estar cerrado."""
    destino = destino or datos()
    with tempfile.TemporaryDirectory(prefix="jarvis-restaurar-") as t:
        _extraer(copia, Path(t))
        nuevos = Path(t) / "datos"
        previa = None
        if any(destino.glob("*.db")):
            previa = crear(carpeta, conservar=0, origen=destino, prefijo="antes-de-restaurar")
        for db in destino.glob("*.db"):
            if db.name not in EXCLUIDAS:
                for sufijo in ("", "-wal", "-shm"):
                    db.with_name(db.name + sufijo).unlink(missing_ok=True)
        if (nuevos / CHATS).is_dir():
            shutil.rmtree(destino / CHATS, ignore_errors=True)
        for f in nuevos.rglob("*"):
            if f.is_file():
                _copiar(f, destino / f.relative_to(nuevos))
    return previa


def en_uso(destino: Path) -> str | None:
    """Por qué no se puede restaurar ahora, o None."""
    from jarvis_ext import app

    if app.estado_servidor() != "parado":
        return "JARVIS está en marcha. Cierra su ventana (o `jarvisx inicio parar`) y repite."
    cerrojo = destino / "ventana" / "lockfile"
    try:
        cerrojo.unlink(missing_ok=True)  # Edge lo tiene abierto mientras la ventana existe: entonces no se deja borrar
    except OSError:
        return "La ventana de JARVIS está abierta. Ciérrala y repite."
    return None


def si_toca(cfg: jconfig.CopiasConfig) -> None:
    """Copia automática. Nunca impide usar JARVIS: si falla, lo deja escrito en el registro."""
    if not cfg.carpeta:
        return
    try:
        if toca(Path(cfg.carpeta), cfg.cada_h):
            log.info("copia de seguridad: %s", crear(Path(cfg.carpeta), conservar=cfg.conservar))
    except (ErrorCopia, OSError, sqlite3.Error) as exc:
        log.warning("copia de seguridad fallida: %s", exc)


class Vigilante(threading.Thread):
    """En el servidor: mira cada hora si toca copia."""

    def __init__(self, cfg: jconfig.CopiasConfig) -> None:
        super().__init__(name="jarvis-copias", daemon=True)
        self.cfg = cfg

    def run(self) -> None:
        time.sleep(60)  # que el arranque vaya rápido
        while True:
            si_toca(self.cfg)
            time.sleep(3600)


def main(cfg: jconfig.CopiasConfig, argv: list[str]) -> None:
    if not cfg.carpeta:
        raise SystemExit("Falta [copias] carpeta en config\\jarvis.toml")
    carpeta = Path(cfg.carpeta)
    try:
        if not argv:
            final = crear(carpeta, conservar=cfg.conservar)
            print(f"copia hecha y comprobada: {final} ({final.stat().st_size / 1024:.0f} KB)")
        elif argv == ["listar"]:
            print("\n".join(f"{_fecha(c):%d/%m/%Y %H:%M}  {c.stat().st_size / 1024:6.0f} KB  {c}" for c in listar(carpeta))
                  or f"no hay copias en {carpeta}")
        elif argv[0] == "restaurar" and len(argv) <= 2:
            _restaurar_preguntando(carpeta, argv[1:])
        else:
            raise SystemExit("uso: jarvisx copia [listar | restaurar [ARCHIVO.zip]]")
    except (ErrorCopia, OSError, sqlite3.Error) as exc:
        raise SystemExit(str(exc)) from None


def _restaurar_preguntando(carpeta: Path, argv: list[str]) -> None:
    copias = listar(carpeta)
    if not argv and not copias:
        raise ErrorCopia(f"No hay copias en {carpeta}")
    copia = Path(argv[0]) if argv else copias[-1]
    comprobar(copia)
    if motivo := en_uso(datos()):
        raise ErrorCopia(motivo)
    print(f"Se van a cambiar la memoria, las tareas y las conversaciones de {datos()} por las de {copia}.")
    print("Antes se guarda lo que hay ahora.")
    if input("Escribe SI para seguir: ").strip().casefold() not in ("si", "sí"):
        print("No se ha cambiado nada.")
        return
    previa = restaurar(copia, carpeta)
    print("Restaurado." + (f" Lo que había está en {previa}" if previa else ""))
