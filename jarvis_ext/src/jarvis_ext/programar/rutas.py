"""Rutas de «Programar», bajo /v1/jarvis/programar. El trabajo lo hace encargos.py.

    GET    /programar                  proyectos, encargos y si se puede usar
    POST   /programar                  pide algo nuevo: hace el plan
    GET    /programar/{id}             un encargo, con lo que está haciendo
    POST   /programar/{id}/{que}       seguir, aprobar, descartar, parar, deshacer, sin-preguntar
    GET    /programar/{id}/cambios/{ronda}   qué ha cambiado, línea a línea
    GET    /programar/{id}/foto        cómo ha quedado la web
    POST   /programar/{id}/abrir       la web o la carpeta, en este PC
    DELETE /programar/{id}             olvida la conversación; los archivos se quedan
    POST   /programar/cerrar           cierra lo que haya quedado en marcha, como un servidor de pruebas

    POST   /programar/modelo/v1/chat/completions   OpenCode pide un modelo (modelos.py)
    POST   /programar/mcp                          OpenCode prueba una web (vista.py)

Las dos últimas no son para la web: solo contestan a OpenCode, con la ficha de ese arranque y desde este PC.
"""

from __future__ import annotations

import json
import os
import textwrap
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from fastapi import HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from jarvis_ext.config import FreeLLMAPIConfig, ProgramarConfig
from jarvis_ext.ejecuciones import EjecucionCancelada
from jarvis_ext.herramientas._base import ErrorHerramienta, Herramienta
from jarvis_ext.nube import Contador, ErrorNube
from jarvis_ext.pausa import Guardia
from jarvis_ext.permisos import Auditoria, ConfirmadorCola
from jarvis_ext.programar import encargos, vista
from jarvis_ext.programar.encargos import Encargo, ErrorProgramar, Taller, _Activo
from jarvis_ext.programar.modelos import Reparto
from jarvis_ext.programar.motor import ErrorMotor


class Nuevo(BaseModel):
    proyecto: str = Field(default="", max_length=100)  # sin nombre, para algo nuevo, se lo pone JARVIS
    pedido: str = Field(max_length=2 * encargos.MAX_PEDIDO)
    crear: bool = False


class Accion(BaseModel):
    pedido: str = Field(default="", max_length=2 * encargos.MAX_PEDIDO)
    orden: str = Field(default="", max_length=20_000)
    aunque: bool = False


class Abrir(BaseModel):
    que: Literal["web", "carpeta"] = "web"
    arrancar: bool = False  # el usuario ha visto las órdenes de su servidor y dice que sí


class ProbarWeb(Herramienta):
    """Para comprobar lo que hace, como lo usaría una persona."""

    tool_id = "probar_web"
    descripcion = (
        "Abre una página web del proyecto en un navegador, hace los pasos que le digas como los haría una persona y cuenta qué pasa: errores de "
        "JavaScript, archivos que no cargan, si cabe en un móvil, el resultado de cada paso y el texto que se ve. El navegador no tiene Internet.")
    parametros = {
        "pagina": {"type": "string", "description": "Archivo del proyecto («index.html») o dirección de su servidor en este PC "
                                                    "(«http://localhost:5173/»). Vacío: la página de entrada."},
        "pasos": {"type": "array", "description": "Lo que haría el usuario, en orden", "items": {
            "type": "object", "required": ["accion"], "properties": {
                "accion": {"type": "string", "enum": ["clic", "escribe", "tecla", "ver", "espera", "recarga"],
                           "description": "«recarga» vuelve a cargar la página: para ver que lo guardado sigue ahí"},
                "donde": {"type": "string", "description": "Selector CSS («#guardar») o el texto que se ve («Guardar»)"},
                "texto": {"type": "string", "description": "Lo que se escribe, la tecla («Enter») o los milisegundos de espera"}}}},
    }
    espera_s = 90.0

    def __init__(self, taller: Taller, activo: _Activo) -> None:
        self._taller, self._activo = taller, activo

    def hacer(self, pagina: Any = "", pasos: Any = None) -> str:
        if isinstance(pasos, str):  # algunos modelos mandan la lista escrita
            try:
                pasos = json.loads(pasos)
            except ValueError:
                pasos = None
        lista = [p for p in pasos if isinstance(p, dict)] if isinstance(pasos, list) else []
        try:
            return self._taller.probar_web(self._activo, str(pagina or ""), lista).texto
        except vista.SinWeb as exc:
            raise ErrorHerramienta(str(exc)) from None


class CerrarServidor(Herramienta):
    """Solo lo que ha lanzado él: las órdenes que cierran programas están prohibidas (reglas.py)."""

    tool_id = "cerrar_servidor"
    descripcion = "Cierra lo que has lanzado con shell y background: true, como el servidor de la web. Para volver a lanzarlo si has cambiado su código."

    def __init__(self, taller: Taller, activo: _Activo) -> None:
        self._taller, self._activo = taller, activo

    def hacer(self) -> str:
        try:
            return self._taller.cerrar_servidor(self._activo)
        except ErrorMotor as exc:
            raise ErrorHerramienta(str(exc)) from None


SUYAS = (ProbarWeb, CerrarServidor)  # las que tiene OpenCode. No preguntan: LIBRES, en permisos.py


def _titulo(e: Encargo) -> str:
    return textwrap.shorten(e.rondas[0].pedido, 120, placeholder="…")


def resumen(e: Encargo) -> dict[str, Any]:
    r = e.ultima
    return {"id": e.id, "proyecto": e.proyecto, "creado": e.creado, "titulo": _titulo(e), "estado": r.estado, "aviso": r.aviso,
            "rondas": len(e.rondas), "cambiado": r.acabada or r.empezada}


def entero(e: Encargo, taller: Taller) -> dict[str, Any]:
    d = asdict(e)
    del d["creada"]
    for r in d["rondas"]:
        del r["mensaje"], r["huellas"], r["pagina"], r["servidor"]
        for c in r["cambios"]:
            del c["parche"]  # pesa: se pide aparte
    foto = taller.foto(e.id)
    deshace = next((i for i in range(len(e.rondas) - 1, -1, -1) if e.rondas[i].mensaje and e.rondas[i].estado != encargos.DESHECHO), None)
    return {**d, "titulo": _titulo(e), "foto": foto.stat().st_mtime if foto else None, "deshace": deshace,
            "tiene_web": taller.tiene_web(e)}


def montar(router: Any, cfg: ProgramarConfig, libre: FreeLLMAPIConfig, guardia: Guardia) -> None:
    """Lo pone en marcha en el servidor de JARVIS."""
    from openjarvis.core.paths import get_config_dir

    from jarvis_ext import avisos, freellmapi, push

    encargos.instalar(None)
    if not cfg.activo:
        router.get("/programar")(lambda: {"activo": False, "problema": "Está desactivado ([programar] activo en jarvis.toml)"})
        return
    casa = get_config_dir()
    reparto = Reparto(cfg, libre, Contador(casa / "programar.json", cfg.max_dia), freellmapi.Bloqueo(casa / "freellmapi-bloqueo.json"))
    taller = Taller(cfg, casa / "programar", encargos.Archivo(casa / "programar.db"), ConfirmadorCola(cfg.espera_permiso_s, cada_s=0.3), Auditoria(),
                    problema=reparto.problema, entrenando=lambda: Path(guardia.pausa.franky_datos) if guardia.ultimo().entrena else None,
                    avisar=push.y_al_movil(avisos.mostrar))
    encargos.instalar(taller)
    anadir_rutas(router, taller, reparto)


def anadir_rutas(router: Any, taller: Taller, reparto: Reparto) -> None:
    def del_pc(request: Request) -> bool:
        return getattr(request.state, "dispositivo", None) is None

    def intenta(f: Any, *args: Any, **k: Any) -> Any:
        try:
            return f(*args, **k)
        except encargos.CambiosTuyos as exc:
            raise HTTPException(409, {"texto": str(exc), "tuyos": exc.archivos}) from None
        except encargos.ServidorParado as exc:
            raise HTTPException(409, {"texto": str(exc), "arrancar": exc.ordenes}) from None
        except ErrorProgramar as exc:
            raise HTTPException(409, str(exc)) from None

    @router.get("/programar")
    def ver_todo(request: Request) -> dict[str, Any]:
        return {"activo": True, "problema": reparto.problema(), "carpeta": str(taller.raiz), "proyectos": taller.proyectos(),
                "encargos": [resumen(e) for e in taller.lista()],
                "trabajando": taller.trabajando(), "abiertos": taller.abiertos(), "hoy": reparto.contador.hoy(), "max_dia": taller.cfg.max_dia,
                "en_el_pc": del_pc(request)}

    @router.post("/programar")
    def nuevo(p: Nuevo, request: Request) -> dict[str, Any]:
        taller.en_puerto(request.scope["server"][1])
        nombre = p.proyecto.strip() or (encargos.nombre_libre(taller, p.pedido) if p.crear else "")
        return entero(intenta(taller.nuevo, nombre, p.pedido, crear=p.crear), taller)

    @router.post("/programar/cerrar")
    def cerrar() -> dict[str, bool]:
        intenta(taller.cerrar_programas)
        return {"cerrado": True}

    # ── OpenCode ──

    def es_opencode(request: Request) -> _Activo:
        esquema, _, ficha = request.headers.get("authorization", "").partition(" ")
        activo = taller.activo(ficha.strip()) if esquema.casefold() == "bearer" and del_pc(request) else None
        if activo is None:
            raise HTTPException(403, "Solo para el programa que está trabajando")
        return activo

    @router.post("/programar/modelo/v1/chat/completions", response_model=None)
    async def modelo(request: Request) -> Response:
        activo = es_opencode(request)
        try:
            peticion = await run_in_threadpool(activo.tapador.limpiar, await request.json())
            return StreamingResponse(await reparto.pedir(peticion, activo), media_type="text/event-stream")
        except (ErrorNube, EjecucionCancelada) as exc:
            activo.fallo = str(exc)
            # 400 y no 429 o 503: con esos OpenCode insiste por su cuenta, y aquí ya se ha insistido.
            return JSONResponse({"error": {"message": str(exc), "type": "jarvis"}}, 400)

    @router.post("/programar/mcp", response_model=None)
    async def mcp(request: Request) -> Response:
        from openjarvis.mcp.protocol import MCPRequest
        from openjarvis.mcp.server import MCPServer

        activo = es_opencode(request)
        try:
            peticion = json.loads(await request.body())
            pregunta = MCPRequest(method=peticion["method"], params=peticion.get("params") or {}, id=peticion.get("id"))
        except (ValueError, KeyError, TypeError):
            raise HTTPException(400, "Petición no válida") from None
        if pregunta.id is None:  # un aviso: no espera respuesta
            return Response(status_code=202)
        servidor = MCPServer([h(taller, activo) for h in SUYAS], agent_id="programar")
        respuesta = await run_in_threadpool(servidor.handle, pregunta)
        return Response(respuesta.to_json(), media_type="application/json")

    # ── Un encargo ──

    @router.get("/programar/{id_}")
    def ver(id_: str) -> dict[str, Any]:
        return entero(intenta(taller.mirar, id_), taller)

    @router.get("/programar/{id_}/cambios/{ronda}")
    def cambios(id_: str, ronda: int) -> dict[str, Any]:
        rondas = intenta(taller.ver, id_).rondas
        if not 0 <= ronda < len(rondas):
            raise HTTPException(404, "Esa ronda no existe")
        return {"cambios": rondas[ronda].cambios}

    @router.get("/programar/{id_}/foto")
    def foto(id_: str) -> Any:
        archivo = intenta(taller.foto, id_)
        if archivo is None:
            raise HTTPException(404, "No hay foto de esa web")
        return FileResponse(archivo, media_type="image/webp", headers={"Cache-Control": "private, no-cache"})

    @router.post("/programar/{id_}/abrir")
    def abrir(id_: str, p: Abrir, request: Request) -> dict[str, str]:
        if not del_pc(request):
            raise HTTPException(403, "Eso solo se puede abrir en el PC")
        if p.que == "carpeta":
            carpeta = intenta(taller.carpeta, intenta(taller.ver, id_).proyecto)
            os.startfile(carpeta)
            return {"abierta": str(carpeta)}
        try:
            return {"url": intenta(taller.direccion, id_, arrancar=p.arrancar)}
        except vista.SinWeb as exc:
            raise HTTPException(409, str(exc)) from None

    @router.post("/programar/{id_}/{que}")
    def accion(id_: str, que: Literal["seguir", "aprobar", "descartar", "parar", "deshacer", "sin-preguntar"], p: Accion,
               request: Request) -> dict[str, Any]:
        taller.en_puerto(request.scope["server"][1])
        hacer = {"seguir": lambda: taller.seguir(id_, p.pedido), "aprobar": lambda: taller.aprobar(id_), "descartar": lambda: taller.descartar(id_),
                 "parar": lambda: taller.parar(id_), "deshacer": lambda: taller.deshacer(id_, aunque=p.aunque),
                 "sin-preguntar": lambda: taller.no_preguntar_mas(id_, p.orden)}
        intenta(hacer[que])
        return entero(intenta(taller.ver, id_), taller)

    @router.delete("/programar/{id_}")
    def borrar(id_: str) -> dict[str, str]:
        intenta(taller.borrar, id_)
        return {"borrado": id_}
