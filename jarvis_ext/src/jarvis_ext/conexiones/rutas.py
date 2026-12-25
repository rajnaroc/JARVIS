"""Rutas de «Conexiones», bajo /v1/jarvis/conexiones. El trabajo lo hace servicio.py.

    GET    /conexiones                   todas, y cómo va cada una
    PUT    /conexiones/{id}              conecta, o cambia sus ajustes
    DELETE /conexiones/{id}              la quita, con su clave y todo lo leído de ella
    POST   /conexiones/{id}/actualizar   la pone al día ahora
    GET    /conexiones/lugares?q=        sitios que se llaman así, para el tiempo
    POST   /conexiones/archivos          sube un documento o un chat de WhatsApp exportado
    POST   /conexiones/texto             guarda un texto pegado
    DELETE /conexiones/archivos/{id}     borra uno de esos
    DELETE /conexiones/restos            borra lo que dejó la página de antes

Las claves y las carpetas solo se tocan desde este PC; subir un chat, también desde el móvil.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from jarvis_ext.conexiones import meteo
from jarvis_ext.conexiones.fuentes import ErrorConexion
from jarvis_ext.conexiones.servicio import MAX_SUBIDA, actuales
from jarvis_ext.google import ErrorGoogle

Cual = Literal["google", "documentos", "noticias", "tiempo", "github", "notion"]
DESDE_CUALQUIERA = ("noticias", "tiempo")


class Lugar(BaseModel):
    nombre: str = Field(min_length=1, max_length=100)
    zona: str = Field(default="", max_length=200)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Ajustes(BaseModel):
    """Cada conexión usa los suyos."""

    clave: str = Field(default="", max_length=500)
    cliente: str = Field(default="", max_length=300)
    secreto: str = Field(default="", max_length=300)
    carpetas: list[str] = Field(default=[], max_length=50)
    medios: list[str] = Field(default=[], max_length=50)
    lugares: list[Lugar] = Field(default=[], max_length=20)


class Texto(BaseModel):
    titulo: str = Field(default="", max_length=200)
    texto: str = Field(min_length=1, max_length=2_000_000)


def anadir_rutas(router: Any) -> None:
    def del_pc(request: Request) -> bool:
        return getattr(request.state, "dispositivo", None) is None

    def solo_pc(request: Request, id_: str = "") -> None:
        if not del_pc(request) and id_ not in DESDE_CUALQUIERA:
            raise HTTPException(403, "Eso solo se puede cambiar desde el PC")

    @router.get("/conexiones")
    def ver(request: Request) -> dict[str, Any]:
        return {**actuales().ver(), "en_el_pc": del_pc(request)}

    @router.get("/conexiones/lugares")
    def lugares(q: str = "") -> dict[str, Any]:
        try:
            return {"lugares": meteo.buscar(q)}
        except ErrorConexion as exc:
            raise HTTPException(502, str(exc)) from None

    @router.post("/conexiones/archivos")
    def subir(archivo: UploadFile) -> dict[str, Any]:
        try:
            return actuales().guardar_archivo(archivo.filename or "sin nombre.txt", archivo.file.read(MAX_SUBIDA + 1))
        except ErrorConexion as exc:
            raise HTTPException(400, str(exc)) from None

    @router.post("/conexiones/texto")
    def pegar(d: Texto) -> dict[str, Any]:
        try:
            return actuales().guardar_texto(d.titulo, d.texto)
        except ErrorConexion as exc:
            raise HTTPException(400, str(exc)) from None

    @router.delete("/conexiones/archivos/{id_}")
    def borrar(id_: str) -> dict[str, bool]:
        if not actuales().borrar_archivo(id_):
            raise HTTPException(404, "Eso ya no está")
        return {"ok": True}

    @router.delete("/conexiones/restos")
    def restos(request: Request) -> dict[str, bool]:
        solo_pc(request)
        actuales().borrar_restos()
        return {"ok": True}

    @router.put("/conexiones/{id_}")
    def conectar(id_: Cual, d: Ajustes, request: Request) -> dict[str, bool]:
        solo_pc(request, id_)
        try:
            actuales().conectar(id_, d.model_dump())
        except (ErrorConexion, ErrorGoogle) as exc:
            raise HTTPException(400, str(exc)) from None
        return {"ok": True}

    @router.delete("/conexiones/{id_}")
    def quitar(id_: Cual, request: Request) -> dict[str, str]:
        solo_pc(request, id_)
        return {"dicho": actuales().quitar(id_)}

    @router.post("/conexiones/{id_}/actualizar")
    def actualizar(id_: Cual) -> dict[str, bool]:
        return {"ok": actuales().actualizar(id_)}


# Las de OpenJarvis que hacían esto por su cuenta: guardan las claves sin cifrar, no se ponen al día solas y las de mensajería contestan y envían
# sin pasar por los permisos de JARVIS. Ver lo que hay (GET /v1/connectors) sigue abierto: la web lo usa para saber si el servidor contesta.
CERRADAS = (
    ("POST", "/v1/connectors/{id}/connect"), ("POST", "/v1/connectors/{id}/disconnect"), ("POST", "/v1/connectors/{id}/sync"),
    ("GET", "/v1/connectors/{id}/oauth/start"), ("GET", "/v1/connectors/{id}/oauth/callback"),
    ("POST", "/v1/connectors/upload/ingest"), ("POST", "/v1/connectors/upload/ingest/files"),
    ("POST", "/v1/managed-agents/{id}/channels"), ("DELETE", "/v1/managed-agents/{id}/channels/{canal}"),
    ("POST", "/v1/channels/send"), ("POST", "/v1/channels/sendblue/{resto:path}"),
    ("GET", "/webhooks/{resto:path}"), ("POST", "/webhooks/{resto:path}"),
)


def cerradas() -> APIRouter:
    def cerrada() -> None:
        raise HTTPException(410, "JARVIS tiene cerrada esta entrada de OpenJarvis. Lo que se puede conectar está en «Conexiones»")

    router = APIRouter()
    for metodo, ruta in CERRADAS:
        router.add_api_route(ruta, cerrada, methods=[metodo], include_in_schema=False)
    return router
