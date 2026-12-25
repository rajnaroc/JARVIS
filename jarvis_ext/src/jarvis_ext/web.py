"""Rutas propias para la web de JARVIS, bajo /v1/jarvis. Se añaden al crear el servidor de OpenJarvis.

    GET    /v1/jarvis/estado          CPU, RAM, GPU, discos, modelos cargados y pausa
    GET    /v1/jarvis/recuerdos       lo que JARVIS recuerda del usuario
    DELETE /v1/jarvis/recuerdos/{id}  olvida uno
    GET    /v1/jarvis/auditoria       últimas decisiones sobre herramientas
    GET    /v1/jarvis/tareas          próximas ejecuciones, historial y recordatorios
    DELETE /v1/jarvis/recordatorios/{id}
    POST   /v1/jarvis/tareas/{agente}/cancelar   para la ejecución en marcha
    GET    /v1/jarvis/dispositivos    quién puede entrar desde fuera (ver remoto.py)
    POST   /v1/jarvis/dispositivos/codigo   código para vincular otro; solo desde este PC
    DELETE /v1/jarvis/dispositivos/{id}     revoca uno
           /v1/jarvis/push            avisos en ese móvil (ver push.py)
    GET    /v1/jarvis/nube            si Gemini está listo y qué modelos ofrece (ver nube.py)
    POST   /v1/jarvis/nube/chat       conversación con Gemini; no pasa por OpenJarvis
    GET    /v1/jarvis/freellmapi      lo mismo con FreeLLMAPI (ver freellmapi.py)
    POST   /v1/jarvis/freellmapi/chat
    POST   /v1/jarvis/pensar          el modelo local piensa a fondo, sin herramientas (ver pensar.py)
    POST   /v1/jarvis/orden           «pausa», «baja el volumen»…: se hace sin ningún modelo (ver ordenes.py)
    POST   /v1/jarvis/seleccion       el texto seleccionado en otro programa (ver seleccion.py); /recoger se lo lleva
    POST   /v1/jarvis/imagenes        adjunta una imagen y devuelve su número (ver imagenes_web.py)
    POST   /v1/jarvis/imagenes/pantalla   adjunta lo que hay en la pantalla; solo desde este PC
    GET, DELETE /v1/jarvis/imagenes/{id}
           /v1/jarvis/programar       hacer webs y programas (ver programar/rutas.py)
           /v1/jarvis/agentes         los que trabajan solos (ver agentes/rutas.py)
           /v1/jarvis/conexiones      lo que JARVIS puede consultar tuyo (ver conexiones/rutas.py)
    WS     /v1/jarvis/voz             escucha continua de la ventana (ver voz_web.py)
           /v1/jarvis/voz/timbre      con qué voz habla JARVIS
    POST   /v1/jarvis/vincular        cambia un código por una sesión
"""

from __future__ import annotations

import functools
import hashlib
import json
import time
from typing import Any

import httpx
import psutil
from fastapi import Request

from jarvis_ext import avisos, freellmapi, imagenes_web, nube, ordenes, pensar, push, recordatorios, remoto, seleccion, voz_web
from jarvis_ext.agentes import rutas as rutas_agentes
from jarvis_ext.conexiones import rutas as rutas_conexiones
from jarvis_ext.config import FreeLLMAPIConfig, ImagenesConfig, NubeConfig, ProgramarConfig, VozConfig
from jarvis_ext.herramientas.sistema import leer_gpu
from jarvis_ext.pausa import Guardia
from jarvis_ext.programar import encargos, rutas


def medir() -> dict[str, Any]:
    """Estado del equipo en números. Lo que no se puede medir no aparece; nunca se inventa."""
    ram = psutil.virtual_memory()
    discos = []
    for d in psutil.disk_partitions(all=False):
        try:
            u = psutil.disk_usage(d.mountpoint)
        except OSError:
            continue  # lector vacío o unidad bloqueada
        discos.append({"unidad": d.device.rstrip("\\"), "libre": u.free, "total": u.total, "porcentaje": u.percent})
    return {
        "momento": time.time(),
        "cpu": {"uso": psutil.cpu_percent(interval=0.3), "nucleos": psutil.cpu_count(logical=False),
                "hilos": psutil.cpu_count()},
        "ram": {"usada": ram.used, "disponible": ram.available, "total": ram.total, "porcentaje": ram.percent},
        "gpus": leer_gpu(),
        "discos": discos,
        "encendido_s": time.time() - psutil.boot_time(),
    }


def modelos_cargados(host: str) -> list[dict[str, Any]] | None:
    """Modelos que Ollama tiene ahora en memoria. None si Ollama no responde."""
    try:
        r = httpx.get(f"{host}/api/ps", timeout=3)
        r.raise_for_status()
        return [{"nombre": m["name"], "memoria": m.get("size", 0), "en_gpu": m.get("size_vram", 0)}
                for m in r.json().get("models", [])]
    except (httpx.HTTPError, ValueError, KeyError):
        return None


def id_recuerdo(recuerdo: Any) -> str:
    """Identificador estable: no cambia si se añaden o borran otros (un índice sí)."""
    return hashlib.sha256(f"{recuerdo.created_at}|{recuerdo.text}".encode()).hexdigest()[:16]


def olvidar(almacen: Any, id_: str) -> bool:
    """Borra un recuerdo. OpenJarvis solo sabe borrarlos todos; se usa su mismo bloqueo entre procesos."""
    from openjarvis.memory.store import _cross_process_lock

    with almacen._lock, _cross_process_lock(almacen._lock_path()):  # noqa: SLF001
        almacen._sync_from_disk_locked()  # noqa: SLF001
        quedan = [f for f in almacen._facts if id_recuerdo(f) != id_]  # noqa: SLF001
        if len(quedan) == len(almacen._facts):  # noqa: SLF001
            return False
        almacen._facts = quedan  # noqa: SLF001
        almacen._flush()  # noqa: SLF001
    return True


def leer_auditoria(registro: Any, cuantas: int) -> dict[str, Any]:
    """Últimas decisiones, la más reciente primero, y si la cadena de hash sigue íntegra."""
    eventos = sorted(registro.query(limit=10_000), key=lambda e: e.timestamp, reverse=True)
    filas = []
    for e in eventos:
        try:
            detalle = json.loads(e.content_preview)
            herramienta, args = detalle["herramienta"], detalle["argumentos"]
        except (ValueError, KeyError, TypeError):
            continue  # eventos de OpenJarvis, que repiten lo mismo sin detalle
        filas.append({"momento": e.timestamp, "herramienta": herramienta, "decision": e.action_taken,
                      "argumentos": json.dumps(args, ensure_ascii=False)[:300]})
        if len(filas) == cuantas:
            break
    return {"eventos": filas, "integro": registro.verify_chain()[0]}


def crear_router(guardia: Guardia, dispositivos: Any, nube_cfg: NubeConfig | None = None,
                 voz_cfg: VozConfig | None = None, libre_cfg: FreeLLMAPIConfig | None = None,
                 imagenes_cfg: ImagenesConfig | None = None, programar_cfg: ProgramarConfig | None = None) -> Any:
    from fastapi import APIRouter, Body, HTTPException, Query
    from openjarvis.core.paths import get_config_dir

    router = APIRouter(prefix="/v1/jarvis", tags=["jarvis"])

    # `def` y no `async def`: FastAPI las ejecuta en hilos y no frenan el servidor.
    @router.get("/estado")
    def estado() -> dict[str, Any]:
        e = guardia.ultimo()
        return {**medir(), "modelos": modelos_cargados(guardia.pausa.ollama_host),
                "pausa": {"activa": e.pausada, "motivo": e.motivo}}

    @router.get("/recuerdos")
    def recuerdos() -> dict[str, Any]:
        from openjarvis.cli.memory_cmd import _get_fact_store

        return {"recuerdos": [
            {"id": id_recuerdo(f), "texto": f.text, "origen": f.source, "creado": f.created_at,
             "en_uso": f.trusted_for_recall}
            for f in reversed(_get_fact_store().list())]}

    @router.delete("/recuerdos/{id_}")
    def borrar(id_: str) -> dict[str, Any]:
        from openjarvis.cli.memory_cmd import _get_fact_store

        if not olvidar(_get_fact_store(), id_):
            raise HTTPException(404, "Ese recuerdo ya no existe")
        return {"borrado": id_}

    @router.get("/auditoria")
    def auditoria(cuantas: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
        from openjarvis.security.audit import AuditLogger

        registro = AuditLogger(get_config_dir() / "audit.db")
        try:
            return leer_auditoria(registro, cuantas)
        finally:
            registro._conn.close()  # noqa: SLF001

    @router.get("/tareas")
    def tareas() -> dict[str, Any]:
        from jarvis_ext import automatizacion

        r, taller = recordatorios.activos(), encargos.actual()
        return {**automatizacion.resumen(automatizacion.Planificador.registro), "recordatorios": r.lista() if r else [],
                "programando": bool(taller and taller.trabajando())}

    @router.delete("/recordatorios/{id_}")
    def quitar_recordatorio(id_: str) -> dict[str, Any]:
        r = recordatorios.activos()
        if r is None or not r.quitar(id_):
            raise HTTPException(404, "Ese recordatorio ya no está")
        return {"borrado": id_}

    @router.post("/tareas/{agente}/cancelar")
    def cancelar(agente: str) -> dict[str, Any]:
        from jarvis_ext import ejecuciones

        if not ejecuciones.cancelar(agente):
            raise HTTPException(409, "No está en marcha")
        return {"cancelada": agente}

    @router.post("/orden")
    def orden(request: Request, texto: str = Body(embed=True, max_length=20_000)) -> dict[str, Any]:
        """Qué ha pasado, o null si no es una orden corta y tiene que contestar un modelo."""
        if taller := encargos.actual():
            taller.en_puerto(request.scope["server"][1])
        return {"respuesta": ordenes.atender(texto)}

    nube_cfg = nube_cfg or NubeConfig()
    nube.anadir_rutas(router, nube_cfg, nube.Contador(get_config_dir() / "nube.json", nube_cfg.max_dia))
    libre_cfg = libre_cfg or FreeLLMAPIConfig()
    freellmapi.anadir_rutas(router, libre_cfg, nube.Contador(get_config_dir() / "freellmapi.json", libre_cfg.max_dia),
                            freellmapi.Bloqueo(get_config_dir() / "freellmapi-bloqueo.json"))
    pensar.anadir_rutas(router, guardia)
    seleccion.anadir_rutas(router)
    imagenes_web.anadir_rutas(router, imagenes_cfg or ImagenesConfig())
    rutas.montar(router, programar_cfg or ProgramarConfig(), libre_cfg, guardia)
    rutas_agentes.anadir_rutas(router)
    rutas_conexiones.anadir_rutas(router)
    voz_web.anadir_rutas(router, voz_cfg or VozConfig(), guardia)
    remoto.anadir_rutas(router, dispositivos, avisos.en_segundo_plano)
    moviles = push.Avisos(get_config_dir() / "push.db", lambda: {d.id for d in dispositivos.lista()})
    push.instalar(moviles)
    push.anadir_rutas(router, moviles)
    return router


def instalar(guardia: Guardia, dispositivos: Any = None, nombres: Any = None,
             nube_cfg: NubeConfig | None = None, voz_cfg: VozConfig | None = None,
             libre_cfg: FreeLLMAPIConfig | None = None, imagenes_cfg: ImagenesConfig | None = None,
             programar_cfg: ProgramarConfig | None = None) -> None:
    """Hace que create_app de OpenJarvis incluya las rutas de JARVIS. Idempotente."""
    from openjarvis.server import app as modulo

    dispositivos, nombres = dispositivos or remoto.abrir_dispositivos(), nombres or remoto.Nombres()
    original = getattr(modulo.create_app, "_jarvis_original", modulo.create_app)

    @functools.wraps(original)
    def create_app(*args: Any, **kwargs: Any) -> Any:
        app = original(*args, **kwargs)
        antes = len(app.router.routes)
        app.include_router(crear_router(guardia, dispositivos, nube_cfg, voz_cfg, libre_cfg, imagenes_cfg, programar_cfg))
        app.include_router(rutas_conexiones.cerradas())
        # La web captura todo lo que no conoce («/{full_path:path}»): las nuestras van delante.
        rutas = app.router.routes
        rutas[:] = rutas[antes:] + rutas[:antes]
        # La última que se añade es la primera por la que se pasa: nada llega a OpenJarvis sin cruzarla.
        app.add_middleware(remoto.Puerta, dispositivos=dispositivos, nombres=nombres)
        return app

    create_app._jarvis_original = original  # type: ignore[attr-defined]
    modulo.create_app = create_app
