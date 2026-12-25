"""Tareas programadas y agentes persistentes, con límites.

Usa el planificador, el ejecutor y la base de agentes de OpenJarvis y añade lo que les falta:

- una ejecución de agente cada vez (hay una sola gráfica), con tiempo máximo y cancelación de verdad;
- reintentos contados, y tras varios fallos seguidos la tarea deja de lanzarse sola;
- intervalo mínimo, para que nada se relance sin parar;
- si el PC estaba apagado o en pausa a su hora, se hace una vez al volver;
- cambiar, crear o pausar una tarea tiene efecto sin reiniciar;
- historial de ejecuciones en ~/.openjarvis/automatizacion.db.
"""

from __future__ import annotations

import datetime as dt
import functools
import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from openjarvis.agents.errors import FatalError
from openjarvis.agents.scheduler import AgentScheduler, _next_cron_fire

from jarvis_ext import avisos, ejecuciones
from jarvis_ext.agentes import perfil, vigias
from jarvis_ext.config import AutomatizacionConfig
from jarvis_ext.pausa import Guardia, MotorEnPausa

log = logging.getLogger("jarvis_ext.automatizacion")

NUNCA = float("inf")
GRACIA_S = 15.0  # lo atrasado no se lanza hasta que el servidor lleva un poco en marcha
UNA_VEZ = "una_vez"
LARGA_S = 60.0  # si lo has lanzado tú y tarda más, avisa al acabar
CERRANDO = "JARVIS se está cerrando"
_hilo = threading.local()
_planificador: Optional["Planificador"] = None

ACTIVIDADES = {
    "Preparing tick...": "Preparando…", "Generating response...": "Pensando…",
    "Retrying (empty response)...": "Respuesta vacía: repitiendo…", "Finalizing...": "Terminando…",
}


class HorarioNoValido(ValueError):
    """El horario no se entiende o se repetiría demasiado."""


# ---------------------------------------------------------------------------
# Horarios
# ---------------------------------------------------------------------------

def validar(tipo: str, valor: Any, minimo_s: float, ahora: Optional[float] = None) -> None:
    """Comprueba un horario. Lanza HorarioNoValido con un texto para el usuario."""
    ahora = time.time() if ahora is None else ahora
    if tipo == "interval":
        try:
            segundos = float(valor)
        except (TypeError, ValueError):
            raise HorarioNoValido(f"el intervalo «{valor}» no es un número de segundos") from None
        if not segundos >= minimo_s:  # así también se rechaza NaN
            raise HorarioNoValido(f"el intervalo mínimo son {minimo_s / 60:g} minutos")
    elif tipo == "cron":
        try:
            momentos, t = [], ahora
            for _ in range(6):
                t = _next_cron_fire(str(valor), t)
                momentos.append(t)
        except Exception as exc:  # noqa: BLE001 - croniter lanza varios tipos
            raise HorarioNoValido(f"no entiendo el horario cron «{valor}»") from exc
        if min(b - a for a, b in zip(momentos, momentos[1:])) < minimo_s:
            raise HorarioNoValido(f"«{valor}» se repite cada menos de {minimo_s / 60:g} minutos")
    elif tipo == UNA_VEZ:
        try:
            dt.datetime.fromisoformat(str(valor))
        except ValueError:
            raise HorarioNoValido(f"no entiendo la fecha «{valor}»") from None


def _anterior_cron(expresion: str, ahora: float) -> float:
    from croniter import croniter

    return croniter(expresion, dt.datetime.fromtimestamp(ahora).astimezone()).get_prev(dt.datetime).timestamp()


def proxima(tipo: str, valor: Any, ultima: float, ahora: float, recuperar_s: float) -> float:
    """Cuándo toca. `ultima`: última vez que le tocó (o cuándo se creó)."""
    if tipo == "interval":
        momento = ultima + float(valor)
        return momento if momento > ahora else ahora + GRACIA_S
    if tipo == "cron":
        anterior = _anterior_cron(str(valor), ahora)
        if anterior > ultima and ahora - anterior <= recuperar_s:
            return ahora + GRACIA_S
        return _next_cron_fire(str(valor), ahora)
    if tipo == UNA_VEZ:
        momento = dt.datetime.fromisoformat(str(valor)).timestamp()
        return momento if momento > ahora else ahora + GRACIA_S
    return NUNCA


# ---------------------------------------------------------------------------
# Historial
# ---------------------------------------------------------------------------

class Registro:
    """Historial de ejecuciones y, por agente, última vez que le tocó y fallos seguidos."""

    CONSERVAR = 1000

    def __init__(self, ruta: Path | str) -> None:
        self._candado = threading.RLock()
        self._c = sqlite3.connect(str(ruta), check_same_thread=False)
        self._c.row_factory = sqlite3.Row
        self._c.execute("PRAGMA journal_mode=WAL")
        self._c.executescript("""
            CREATE TABLE IF NOT EXISTS ejecuciones (
                id INTEGER PRIMARY KEY AUTOINCREMENT, agente TEXT NOT NULL, nombre TEXT NOT NULL,
                programada INTEGER NOT NULL, inicio REAL NOT NULL, fin REAL, estado TEXT NOT NULL,
                intentos INTEGER NOT NULL DEFAULT 0, detalle TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS horarios (
                agente TEXT PRIMARY KEY, clave TEXT NOT NULL, ultima REAL NOT NULL,
                fallos INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS detalles (
                ejecucion INTEGER PRIMARY KEY, texto TEXT NOT NULL, datos TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS vigias (
                agente TEXT PRIMARY KEY, clave TEXT NOT NULL, estado TEXT NOT NULL);
        """)
        # Lo que quedara a medias es de un servidor que ya no existe.
        self._c.execute("UPDATE ejecuciones SET estado='interrumpida', fin=inicio, "
                        "detalle='JARVIS se cerró a medias' WHERE estado='en marcha'")
        self._c.commit()

    def _hacer(self, sql: str, *valores: Any) -> sqlite3.Cursor:
        with self._candado:
            cursor = self._c.execute(sql, valores)
            self._c.commit()
            return cursor

    def empezar(self, agente: str, nombre: str, programada: bool) -> int:
        return int(self._hacer("INSERT INTO ejecuciones(agente,nombre,programada,inicio,estado) VALUES(?,?,?,?,?)",
                               agente, nombre, int(programada), time.time(), "en marcha").lastrowid or 0)

    def terminar(self, id_: int, estado: str, intentos: int, detalle: str, datos: Optional[dict[str, Any]] = None) -> None:
        """`datos`: los pasos, los archivos y los modelos (Testigo.detalle). Con ellos se guarda también el texto entero."""
        self._hacer("UPDATE ejecuciones SET fin=?, estado=?, intentos=?, detalle=? WHERE id=?",
                    time.time(), estado, intentos, detalle[:2000], id_)
        if datos is not None:
            # Si han borrado el agente mientras trabajaba, no se guarda nada suyo.
            self._hacer("INSERT OR REPLACE INTO detalles(ejecucion,texto,datos) SELECT ?,?,? WHERE EXISTS(SELECT 1 FROM ejecuciones WHERE id=?)",
                        id_, detalle, json.dumps(datos, ensure_ascii=False), id_)
        for tabla, clave in (("ejecuciones", "id"), ("detalles", "ejecucion")):
            self._hacer(f"DELETE FROM {tabla} WHERE {clave} <= (SELECT MAX(id) FROM ejecuciones) - ?", self.CONSERVAR)

    def con_detalle(self, agente: str, cuantas: int = 30) -> list[dict[str, Any]]:
        """Las últimas veces de ese agente, enteras. La más reciente primero."""
        with self._candado:
            filas = self._c.execute("SELECT e.*, d.texto, d.datos FROM ejecuciones e LEFT JOIN detalles d ON d.ejecucion=e.id "
                                    "WHERE agente=? ORDER BY id DESC LIMIT ?", (agente, cuantas)).fetchall()
        return [{**{k: f[k] for k in f.keys() if k not in ("texto", "datos")}, "programada": bool(f["programada"]),
                 "detalle": f["texto"] if f["texto"] is not None else f["detalle"], **(json.loads(f["datos"]) if f["datos"] else {})}
                for f in filas]

    def olvidar(self, agente: str) -> None:
        self._hacer("DELETE FROM detalles WHERE ejecucion IN (SELECT id FROM ejecuciones WHERE agente=?)", agente)
        self._hacer("DELETE FROM ejecuciones WHERE agente=?", agente)
        self._hacer("DELETE FROM horarios WHERE agente=?", agente)
        self._hacer("DELETE FROM vigias WHERE agente=?", agente)

    def de_hoy(self, agente: str) -> int:
        """Veces que se ha puesto a trabajar solo desde las 12 de la noche."""
        hoy = dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        with self._candado:
            return self._c.execute("SELECT COUNT(*) FROM ejecuciones WHERE agente=? AND programada=1 AND inicio>=?", (agente, hoy)).fetchone()[0]

    def vigia(self, agente: str, clave: str) -> Optional[dict[str, Any]]:
        """Lo que ya se había visto (agentes/vigias.py), o None si ahora vigila otra cosa."""
        with self._candado:
            f = self._c.execute("SELECT estado FROM vigias WHERE agente=? AND clave=?", (agente, clave)).fetchone()
        return json.loads(f["estado"]) if f else None

    def poner_vigia(self, agente: str, clave: str, estado: dict[str, Any]) -> None:
        self._hacer("INSERT OR REPLACE INTO vigias(agente,clave,estado) VALUES(?,?,?)", agente, clave, json.dumps(estado, ensure_ascii=False))

    def ultimas(self, cuantas: int = 50, agente: str = "") -> list[dict[str, Any]]:
        with self._candado:
            filas = self._c.execute(
                "SELECT * FROM ejecuciones WHERE ?='' OR agente=? ORDER BY id DESC LIMIT ?",
                (agente, agente, cuantas)).fetchall()
        return [{**dict(f), "programada": bool(f["programada"])} for f in filas]

    def horario(self, agente: str, clave: str, desde: float) -> float:
        """Última vez que le tocó. Si el horario ha cambiado, se empieza a contar desde ahora."""
        with self._candado:
            f = self._c.execute("SELECT clave, ultima FROM horarios WHERE agente=?", (agente,)).fetchone()
            if f is not None and f["clave"] == clave:
                return float(f["ultima"])
            ultima = desde if f is None else time.time()
            self._hacer("INSERT INTO horarios(agente,clave,ultima) VALUES(?,?,?) "
                        "ON CONFLICT(agente) DO UPDATE SET clave=excluded.clave, ultima=excluded.ultima, fallos=0",
                        agente, clave, ultima)
            return ultima

    def tocar(self, agente: str) -> None:
        self._hacer("UPDATE horarios SET ultima=? WHERE agente=?", time.time(), agente)

    def fallos(self, agente: str) -> int:
        with self._candado:
            f = self._c.execute("SELECT fallos FROM horarios WHERE agente=?", (agente,)).fetchone()
        return int(f["fallos"]) if f else 0

    def poner_fallos(self, agente: str, cuantos: int) -> None:
        self._hacer("UPDATE horarios SET fallos=? WHERE agente=?", cuantos, agente)

    def cerrar(self) -> None:
        with self._candado:
            self._c.close()


# ---------------------------------------------------------------------------
# Planificador
# ---------------------------------------------------------------------------

class Planificador(AgentScheduler):
    """El planificador de OpenJarvis con los límites de JARVIS."""

    # Los pone instalar(); son de clase porque OpenJarvis construye el planificador él mismo.
    cfg: AutomatizacionConfig
    guardia: Guardia
    registro: Registro
    oficina: Any = None  # agentes/obrero.py; None: no hay agentes nuevos
    vigias: Any = None  # agentes/vigias.py
    cada_s = 5.0

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        global _planificador
        super().__init__(*args, **kwargs)
        self._repasado = 0.0
        self._hilos: list[threading.Thread] = []
        self._mirando: set[str] = set()
        self._tope: dict[str, dt.date] = {}  # qué día se avisó de que ya ha trabajado demasiado
        _planificador = self

    @staticmethod
    def _horario(agente: dict[str, Any]) -> tuple[str, Any, str]:
        c = agente.get("config") or {}
        tipo, valor = str(c.get("schedule_type") or "manual"), c.get("schedule_value")
        return tipo, valor, f"{tipo}|{valor}" + (f"|{_cada(agente):g}" if tipo == vigias.WEB else "")

    def register_agent(self, agent_id: str) -> None:
        agente = self._manager.get_agent(agent_id)
        if agente is None:
            raise ValueError(f"Agent {agent_id} not found")
        tipo, valor, clave = self._horario(agente)
        siguiente = NUNCA
        if tipo in (vigias.CARPETA, vigias.WEB) and self.vigias is not None and perfil.es_nuevo(agente):
            mirada = tipo == vigias.WEB and self.registro.vigia(agent_id, f"{tipo}|{valor}") is not None
            ultima = self.registro.horario(agent_id, clave, time.time())  # siempre: en esa fila se cuentan también los fallos
            siguiente = ultima + _cada(agente) if mirada else time.time()
        elif tipo in ("cron", "interval", UNA_VEZ):
            try:
                validar(tipo, valor, self.cfg.intervalo_min_s)
            except HorarioNoValido as exc:
                # No se lanza el error: OpenJarvis registra todas seguidas y una mala las dejaría a todas fuera.
                log.warning("«%s» no se programa: %s", agente["name"], exc)
                self._manager.update_agent(agent_id, status="needs_attention")
                self._manager.update_summary_memory(agent_id, f"ERROR: no se ha programado: {exc}.")
            else:
                ultima = self.registro.horario(agent_id, clave, agente.get("created_at") or time.time())
                siguiente = proxima(tipo, valor, ultima, time.time(), self.cfg.recuperar_h * 3600)
        with self._lock:
            self._agents[agent_id] = {"schedule_type": tipo, "schedule_value": valor, "clave": clave,
                                      "next_fire": siguiente, "cada_s": _cada(agente)}

    def siguiente(self, agent_id: str) -> Optional[float]:
        with self._lock:
            info = self._agents.get(agent_id)
        return info["next_fire"] if info and info["next_fire"] != NUNCA else None

    def repasar(self) -> None:
        """Pone al día las tareas creadas, cambiadas o borradas desde la web o el chat."""
        vivos = {a["id"]: self._horario(a)[2] for a in self._manager.list_agents()}
        with self._lock:
            conocidos = {k: v["clave"] for k, v in self._agents.items()}
        for id_ in conocidos.keys() - vivos.keys():
            self.deregister_agent(id_)
            ejecuciones.cancelar(id_, "se ha borrado la tarea")
        for id_, clave in vivos.items():
            if conocidos.get(id_) != clave:
                self.register_agent(id_)

    def _reconcile(self) -> None:
        """El de OpenJarvis soltaba el bloqueo sin parar el trabajo. Aquí el tiempo lo limita el testigo."""

    def _check_due_agents(self) -> None:
        if time.monotonic() - self._repasado >= self.cada_s:
            self.repasar()
            self._repasado = time.monotonic()
        ahora = time.time()
        with self._lock:
            tocan = sorted((i["next_fire"], a) for a, i in self._agents.items() if i["next_fire"] <= ahora)
        pausada = bool(tocan) and self.guardia.ultimo().pausada
        for _, id_ in tocan:
            if self._stop_event.is_set():
                return
            self._lanzar(id_, pausada)

    def _lanzar(self, id_: str, pausada: bool = False) -> None:
        agente = self._manager.get_agent(id_)
        if agente is None or agente["status"] == "running":
            return
        if pausada and not perfil.sin_grafica(agente):
            return  # no se pierde: sigue pendiente y sale al acabar la pausa
        vigila = agente["config"].get("schedule_type") in (vigias.CARPETA, vigias.WEB)
        if agente["status"] in ("paused", "archived", "budget_exceeded", "needs_attention"):
            self._avanzar(id_)
            return
        if self.registro.fallos(id_) >= self.cfg.max_fallos:
            self.registro.poner_fallos(id_, 0)  # estaba parada y la han reactivado: cuenta nueva
        self._avanzar(id_)  # antes de ejecutar: si el PC se apaga a medias no se repite sola
        if vigila:
            self._aparte(lambda: self._vigilar(id_, agente))
            return
        log.info("toca «%s»", agente["name"])
        self._aparte(lambda: self._ejecutar(id_, agente))

    def _aparte(self, hacer: Callable[[], None]) -> None:
        """Cada una en su hilo: la que tarda, o la que espera tu permiso, no retrasa a las demás."""
        hilo = threading.Thread(target=hacer, name="jarvis-agente", daemon=True)
        self._hilos = [h for h in self._hilos if h.is_alive()] + [hilo]
        hilo.start()

    def borrar(self, id_: str) -> bool:
        """El agente y lo que ha contado; lo que haya guardado se queda en su carpeta. True si estaba trabajando."""
        self._manager.delete_agent(id_)
        self.deregister_agent(id_)
        trabajaba = ejecuciones.cancelar(id_, "lo has borrado")
        self.registro.olvidar(id_)
        return trabajaba

    def lanzar(self, id_: str, causa: str = "", *, programada: bool = False) -> None:
        """Ahora mismo. ValueError si ya está en marcha."""
        if ejecuciones.de_agente(id_) is not None:
            raise ValueError("ya está en marcha")
        self._manager.start_tick(id_)

        def hacer() -> None:
            _hilo.programada, _hilo.causa = programada, causa
            try:
                self._executor.execute_tick(id_, lock_already_held=True)
            except Exception:  # noqa: BLE001 - ya está apuntado en el historial
                log.exception("fallo al ejecutar %s", id_)

        self._aparte(hacer)

    def _vigilar(self, id_: str, agente: dict[str, Any]) -> None:
        """Mira si hay algo nuevo y, si lo hay, lo pone a trabajar."""
        with self._lock:
            if id_ in self._mirando:
                return
            self._mirando.add(id_)
        try:
            tipo, valor, _ = self._horario(agente)
            novedad = self.vigias.mirar(id_, agente["name"], tipo, str(valor))
            if novedad is None or self._stop_event.is_set():
                return
            if self.registro.de_hoy(id_) >= vigias.MAX_DIA:
                if self._tope.get(id_) != dt.date.today():
                    self._tope[id_] = dt.date.today()
                    self.oficina.avisar(agente["name"], f"Hoy ya ha trabajado {vigias.MAX_DIA} veces. Sigue mañana con lo que haya nuevo.")
                return
            log.info("«%s» tiene algo nuevo en %s", agente["name"], valor)
            _hilo.programada, _hilo.causa, _hilo.fin, _hilo.suyos = True, novedad.causa, "", []
            self._executor.execute_tick(id_)
            if _hilo.fin in ("bien", "igual", "cancelada"):
                self.vigias.visto(id_, tipo, str(valor), novedad, _hilo.suyos)
            elif _hilo.fin == "error":  # lo nuevo sigue pendiente: otra vez, pero no enseguida
                with self._lock:
                    if id_ in self._agents:
                        self._agents[id_]["next_fire"] = time.time() + 600 * max(1, self.registro.fallos(id_))
        except Exception:  # noqa: BLE001 - una tarea no puede tirar el planificador
            log.exception("fallo al vigilar «%s»", agente["name"])
        finally:
            _hilo.programada, _hilo.causa = False, ""
            with self._lock:
                self._mirando.discard(id_)

    def _ejecutar(self, id_: str, agente: dict[str, Any]) -> None:
        _hilo.programada, _hilo.fin, _hilo.causa = True, "", ""
        try:
            self._executor.execute_tick(id_)
        except Exception:  # noqa: BLE001 - una tarea no puede tirar el planificador
            log.exception("fallo al ejecutar «%s»", agente["name"])
        finally:
            _hilo.programada = False
        if _hilo.fin == "aplazada":  # ha empezado a entrenar FrankyCoach a mitad: se repite entera al acabar
            with self._lock:
                if id_ in self._agents:
                    self._agents[id_]["next_fire"] = time.time()
        elif agente["config"].get("schedule_type") == UNA_VEZ:
            # ya está hecha: que no vuelva a salir al reiniciar
            actual = self._manager.get_agent(id_)
            if actual is not None:
                self._manager.update_agent(id_, config={**actual["config"], "schedule_type": "manual",
                                                        "schedule_value": ""})

    def _avanzar(self, id_: str) -> None:
        with self._lock:
            info = self._agents.get(id_)
            if info is None:
                return
            tipo, valor = info["schedule_type"], info["schedule_value"]
            info["next_fire"] = (time.time() + float(valor) if tipo == "interval"
                                 else time.time() + info["cada_s"] if tipo in (vigias.CARPETA, vigias.WEB)
                                 else _next_cron_fire(str(valor)) if tipo == "cron" else NUNCA)
        if tipo != vigias.CARPETA:  # se mira cada pocos segundos: no hace falta apuntarlo
            self.registro.tocar(id_)

    def request_stop(self) -> None:
        super().request_stop()
        ejecuciones.cancelar_todas(CERRANDO)

    def wait_stopped(self, timeout: float = 10.0) -> bool:
        limite = time.monotonic() + timeout
        for hilo in self._hilos:  # para que quede apuntado que se han parado
            hilo.join(max(0.0, limite - time.monotonic()))
        return super().wait_stopped(max(0.1, limite - time.monotonic()))


def _cada(agente: dict[str, Any]) -> float:
    """Cada cuánto se mira lo que vigila."""
    c = agente.get("config") or {}
    if c.get("schedule_type") != vigias.WEB:
        return vigias.CADA_CARPETA_S
    try:
        return max(vigias.MIN_WEB_S, float(c.get("cada_s") or vigias.CADA_WEB_S))
    except (TypeError, ValueError):
        return vigias.CADA_WEB_S


def planificador() -> Optional[Planificador]:
    """El planificador en marcha, o None si este proceso no es el servidor."""
    return _planificador if _planificador is not None and _planificador.is_running else None


# ---------------------------------------------------------------------------
# Ejecutor
# ---------------------------------------------------------------------------

def _mensaje(exc: BaseException) -> str:
    causa = exc.__cause__ if isinstance(exc.__cause__, MotorEnPausa) else exc
    return str(causa) or type(causa).__name__


def instalar(cfg: AutomatizacionConfig, guardia: Guardia, registro: Registro,
             *, avisar: Callable[[str, str], None] = avisos.en_segundo_plano, oficina: Any = None) -> None:
    """Sustituye el planificador y envuelve el ejecutor de OpenJarvis. Idempotente.

    `oficina` hace el trabajo de los agentes nuevos (agentes/obrero.py); los demás siguen el camino de OpenJarvis."""
    import openjarvis.agents.scheduler as modulo
    from openjarvis.agents.errors import classify_error
    from openjarvis.agents.executor import AgentExecutor

    Planificador.cfg, Planificador.guardia, Planificador.registro, Planificador.oficina = cfg, guardia, registro, oficina
    Planificador.vigias = oficina.vigias(registro) if oficina is not None else None
    modulo.AgentScheduler = Planificador  # type: ignore[misc]

    turno = threading.Semaphore(1)
    originales = {n: getattr(getattr(AgentExecutor, n), "_jarvis_original", getattr(AgentExecutor, n))
                  for n in ("execute_tick", "_run_with_retries", "_finalize_tick", "_set_activity")}

    def esperar_turno(self: Any, testigo: ejecuciones.Testigo, cola: Any) -> None:
        esperado = 0
        while not cola.acquire(timeout=0.5):
            testigo.comprobar()
            if esperado % 60 == 0:  # cada 30 s: OpenJarvis da por muerta la que lleva 10 min sin señales
                self._set_activity(testigo.agente, "En cola: hay otra en marcha")
            esperado += 1

    def _run_with_retries(self: Any, agente: dict[str, Any]) -> Any:
        testigo = ejecuciones.actual()
        if testigo is None:
            return originales["_run_with_retries"](self, agente)
        nuevo = oficina is not None and perfil.es_nuevo(agente)
        libre = nuevo and perfil.sin_grafica(agente)
        cola = oficina.turno if libre else turno
        esperar_turno(self, testigo, cola)
        try:
            segundos = float((agente.get("config") or {}).get("timeout_seconds") or 0)
            maximo = oficina.cfg.agentes.max_minutos if nuevo else cfg.max_minutos
            testigo.limitar(segundos if segundos > 0 else maximo * 60)
            testigo.leyo_privado = nuevo and any(x.get("privado") for x in registro.con_detalle(agente["id"], 5))
            pendientes = [m["id"] for m in self._manager.get_pending_messages(agente["id"])]
            for intento in range(1, cfg.intentos + 1):
                testigo.intentos = intento
                testigo.comprobar()
                try:
                    if not libre:
                        guardia.comprobar()
                    resultado = oficina.trabajar(self, agente, testigo) if nuevo else self._invoke_agent(agente)
                    testigo.comprobar()  # por si el agente se tragó la cancelación
                    return resultado
                except MotorEnPausa as exc:
                    raise FatalError(str(exc)) from exc
                except Exception as exc:  # noqa: BLE001 - classify_error decide
                    testigo.comprobar()
                    error = classify_error(exc)
                    if not error.retryable or intento == cfg.intentos:
                        raise error from exc
                    espera = cfg.espera_reintento_s * 2 ** (intento - 1)
                    log.info("«%s»: intento %d de %d fallido (%s); otro en %g s", agente["name"], intento,
                             cfg.intentos, exc, espera)
                    self._set_activity(agente["id"], f"Ha fallado; intento {intento + 1} de {cfg.intentos}")
                    testigo.dormir(espera)
                    _devolver(self._manager, pendientes)
        finally:
            cola.release()
        raise FatalError("sin intentos")  # cfg.intentos >= 1: no se llega

    def _finalize_tick(self: Any, agent_id: str, result: Any, error: Any, duration: float) -> None:
        testigo = ejecuciones.actual()
        if testigo is None:
            return originales["_finalize_tick"](self, agent_id, result, error, duration)
        antes = self._manager.get_agent(agent_id) or {}
        resumen = antes.get("summary_memory") or ""
        originales["_finalize_tick"](self, agent_id, result, error, duration)
        programada = testigo.programada
        nombre = antes.get("name", agent_id)
        intentos, datos = testigo.intentos, testigo.detalle()
        _hilo.suyos = [*testigo.archivos, *testigo.movidos]

        if error is None:
            registro.poner_fallos(agent_id, 0)
            texto = (result.content or "") if result else ""
            igual = perfil.sin_novedad(texto) and (programada or bool(testigo.causa))
            _hilo.fin = "igual" if igual else "bien"
            registro.terminar(testigo.id, _hilo.fin, intentos, texto, datos)
            if cfg.avisar and not igual and (programada or testigo.causa or (duration > LARGA_S and perfil.es_nuevo(antes))):
                avisar(nombre, texto or "Terminada, sin nada que contar.")
        elif testigo.cancelada and not testigo.agotada:
            self._manager.update_agent(agent_id, status="idle")
            self._manager.update_summary_memory(agent_id, resumen)  # cancelar no borra lo último que hizo
            _hilo.fin = "cerrando" if testigo.motivo == CERRANDO else "cancelada"
            registro.terminar(testigo.id, "cancelada", intentos, testigo.motivo, datos)
        elif isinstance(error.__cause__, MotorEnPausa):
            self._manager.update_agent(agent_id, status="idle")
            self._manager.update_summary_memory(agent_id, resumen)
            _hilo.fin = "aplazada"
            registro.terminar(testigo.id, _hilo.fin, intentos, _mensaje(error), datos)
        else:
            motivo = _mensaje(error)
            _hilo.fin = "error"
            self._manager.update_summary_memory(agent_id, f"ERROR: {motivo[:2000]}")
            registro.terminar(testigo.id, _hilo.fin, intentos, motivo, datos)
            if programada:
                fallos = registro.fallos(agent_id) + 1
                registro.poner_fallos(agent_id, fallos)
                if fallos >= cfg.max_fallos:
                    motivo = f"Parada tras {fallos} fallos seguidos. Último: {motivo}"
                    self._manager.update_agent(agent_id, status="needs_attention")
                    self._manager.update_summary_memory(agent_id, f"ERROR: {motivo[:2000]}")
                if cfg.avisar:
                    avisar(f"{nombre} ha fallado", motivo)
        if antes.get("status") in ("paused", "archived"):  # pausada o borrada a medias: se respeta
            self._manager.update_agent(agent_id, status=antes["status"])

    def execute_tick(self: Any, agent_id: str, *, lock_already_held: bool = False) -> None:
        if not lock_already_held:
            try:
                if ejecuciones.de_agente(agent_id) is not None:  # OpenJarvis da por muerta la que lleva 10 min sin señales, y puede esperar tu permiso
                    raise ValueError
                self._manager.start_tick(agent_id)
            except ValueError:
                log.info("%s ya está en marcha: no se lanza otra vez", agent_id)
                return
        agente = self._manager.get_agent(agent_id)
        if agente is None:
            return
        with ejecuciones.abrir(agent_id) as testigo:
            testigo.programada, testigo.causa = getattr(_hilo, "programada", False), getattr(_hilo, "causa", "")
            testigo.id = registro.empezar(agent_id, agente["name"], testigo.programada)
            originales["execute_tick"](self, agent_id, lock_already_held=True)

    def _set_activity(self: Any, agent_id: str, activity: str) -> None:
        if activity.startswith("Loading model "):
            activity = f"Cargando {activity.removeprefix('Loading model ')}"
        originales["_set_activity"](self, agent_id, ACTIVIDADES.get(activity, activity))

    for funcion in (execute_tick, _run_with_retries, _finalize_tick, _set_activity):
        nombre = funcion.__name__
        nueva = functools.wraps(originales[nombre])(funcion)
        nueva._jarvis_original = originales[nombre]  # type: ignore[attr-defined]
        setattr(AgentExecutor, nombre, nueva)


def _devolver(gestor: Any, ids: list[str]) -> None:
    """Vuelve a dejar pendientes los mensajes del usuario: el intento fallido los dio por entregados."""
    with gestor._db_lock:  # noqa: SLF001
        gestor._conn.executemany(  # noqa: SLF001
            "UPDATE agent_messages SET status='pending' WHERE id=?", [(i,) for i in ids])
        gestor._conn.commit()  # noqa: SLF001


def resumen(registro: Registro) -> dict[str, Any]:
    """Lo que enseña la web: próximas ejecuciones e historial."""
    p = planificador()
    agentes = p._manager.list_agents() if p else []  # noqa: SLF001
    return {
        "activo": p is not None,
        "tareas": [{"agente": a["id"], "proxima": p.siguiente(a["id"]), "fallos": registro.fallos(a["id"]),  # type: ignore[union-attr]
                    "en_marcha": ejecuciones.de_agente(a["id"]) is not None} for a in agentes],
        "ejecuciones": registro.ultimas(),
    }
