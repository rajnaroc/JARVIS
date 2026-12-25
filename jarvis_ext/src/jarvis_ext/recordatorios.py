"""Recordatorios: un texto y una hora.

Salen a su hora aunque JARVIS esté en pausa por el entreno o a medias con otra tarea: no usan ningún modelo y los mira un hilo
aparte, una vez por segundo. Salen en Windows y en los móviles que lo hayan activado (push.py). Si JARVIS estaba cerrado, salen
al abrirlo y dicen de cuándo eran. Se guardan en ~/.openjarvis/recordatorios.db.
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarvis_ext import automatizacion, tiempo
from jarvis_ext.automatizacion import UNA_VEZ, HorarioNoValido

log = logging.getLogger("jarvis_ext.recordatorios")

MAX = 50
MAX_LETRAS = 200
TARDE_S = 120.0  # desde aquí se dice de cuándo era
REINTENTO_S = 30.0
_activos: Recordatorios | None = None


class Recordatorios:
    def __init__(self, ruta: Path | str, avisar: Callable[[str, str], bool], *, minimo_s: float = 300,
                 recuperar_s: float = 12 * 3600, reloj: Callable[[], float] = time.time) -> None:
        """`avisar(titulo, texto)` dice si ha salido en algún sitio."""
        self._avisar, self._minimo_s, self._recuperar_s, self._reloj = avisar, minimo_s, recuperar_s, reloj
        self._candado, self._parar = threading.RLock(), threading.Event()
        self._c = sqlite3.connect(str(ruta), check_same_thread=False)
        self._c.row_factory = sqlite3.Row
        self._c.execute("CREATE TABLE IF NOT EXISTS recordatorios (id TEXT PRIMARY KEY, que TEXT NOT NULL, "
                        "tipo TEXT NOT NULL, valor TEXT NOT NULL, siguiente REAL NOT NULL)")
        self._c.commit()

    def _hacer(self, sql: str, *valores: Any) -> list[dict[str, Any]]:
        with self._candado, self._c:
            return [dict(f) for f in self._c.execute(sql, valores).fetchall()]

    def lista(self) -> list[dict[str, Any]]:
        return self._hacer("SELECT * FROM recordatorios ORDER BY siguiente")

    def poner(self, que: str, tipo: str, valor: str) -> float:
        """Devuelve cuándo saldrá. HorarioNoValido, con un texto para el usuario, si no se puede."""
        que = " ".join(que.split())
        if not que:
            raise HorarioNoValido("falta qué hay que recordar")
        automatizacion.validar(tipo, valor, self._minimo_s, self._reloj())
        siguiente = self._proximo(tipo, valor)
        if siguiente <= self._reloj():
            raise HorarioNoValido("esa hora ya ha pasado")
        with self._candado:
            if len(self.lista()) >= MAX:
                raise HorarioNoValido(f"ya hay {MAX} recordatorios, que es el máximo")
            self._hacer("INSERT INTO recordatorios VALUES(?,?,?,?,?)", uuid.uuid4().hex[:12], que[:MAX_LETRAS], tipo, valor, siguiente)
        return siguiente

    def quitar(self, id_: str) -> bool:
        with self._candado:
            habia = bool(self._hacer("SELECT 1 FROM recordatorios WHERE id=?", id_))
            self._hacer("DELETE FROM recordatorios WHERE id=?", id_)
        return habia

    def _proximo(self, tipo: str, valor: str) -> float:
        if tipo == UNA_VEZ:
            return dt.datetime.fromisoformat(valor).timestamp()
        ahora = self._reloj()
        return ahora + float(valor) if tipo == "interval" else automatizacion._next_cron_fire(valor, ahora)

    def mirar(self) -> None:
        """Avisa de lo que toque."""
        for r in self._hacer("SELECT * FROM recordatorios WHERE siguiente<=? ORDER BY siguiente", self._reloj()):
            tarde = self._reloj() - r["siguiente"]
            if r["tipo"] != UNA_VEZ:
                self._hacer("UPDATE recordatorios SET siguiente=? WHERE id=?", self._proximo(r["tipo"], r["valor"]), r["id"])
                if tarde > self._recuperar_s:
                    continue  # el de ayer a las 8 ya no sirve: el siguiente
            era = tiempo.decir(dt.datetime.fromtimestamp(r["siguiente"]), dt.datetime.fromtimestamp(self._reloj()))
            hecho = self._avisar("Recordatorio" if tarde < TARDE_S else f"Recordatorio de {era}", r["que"])
            log.info("recordatorio %s (%.0f s tarde)", "avisado" if hecho else "SIN AVISAR", tarde)
            if r["tipo"] == UNA_VEZ and hecho:
                self._hacer("DELETE FROM recordatorios WHERE id=?", r["id"])
            elif r["tipo"] == UNA_VEZ:  # no se pierde: se vuelve a intentar
                self._parar.wait(REINTENTO_S)
                return

    def empezar(self) -> None:
        def bucle() -> None:
            while not self._parar.wait(1.0):
                try:
                    self.mirar()
                except Exception:  # noqa: BLE001 - un fallo no puede dejarte sin los demás
                    log.exception("fallo al mirar los recordatorios")
                    self._parar.wait(REINTENTO_S)

        threading.Thread(target=bucle, name="jarvis-recordatorios", daemon=True).start()

    def cerrar(self) -> None:
        self._parar.set()
        with self._candado:
            self._c.close()


def instalar(recordatorios: Recordatorios | None) -> None:
    global _activos
    _activos = recordatorios


def activos() -> Recordatorios | None:
    """Los del servidor en marcha, o None si este proceso no es el servidor."""
    return _activos


def describir(r: dict[str, Any]) -> str:
    """«Sacar la pizza: hoy a las 18:00 (se repite)»."""
    cuando = tiempo.decir(dt.datetime.fromtimestamp(r["siguiente"]), dt.datetime.now())
    return f"{r['que']}: {cuando}{'' if r['tipo'] == UNA_VEZ else ' (se repite)'}"
