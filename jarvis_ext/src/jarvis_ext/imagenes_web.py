"""Rutas de la web para las imágenes del chat (imagenes.py): subir, ver, borrar y adjuntar la pantalla."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from jarvis_ext import imagenes
from jarvis_ext.config import ImagenesConfig


def anadir_rutas(router: Any, cfg: ImagenesConfig) -> None:
    imagenes.limpiar(cfg.dias)

    @router.post("/imagenes")
    async def subir(request: Request) -> dict[str, str]:
        datos = bytearray()
        async for trozo in request.stream():
            datos += trozo
            if len(datos) > imagenes.MAX_SUBIDA:
                raise HTTPException(413, f"La imagen pesa más de {imagenes.MAX_SUBIDA // 1024**2} MB.")
        imagenes.limpiar(cfg.dias)
        try:
            return {"id": await run_in_threadpool(lambda: imagenes.guardar(imagenes.abrir(bytes(datos))))}
        except imagenes.ErrorImagen as exc:
            raise HTTPException(415, str(exc)) from None

    @router.post("/imagenes/pantalla")
    def pantalla(request: Request) -> dict[str, str]:
        """El botón «Pantalla» del chat. La web enseña la miniatura antes de que la mandes."""
        if getattr(request.state, "dispositivo", None) is not None:
            raise HTTPException(403, "La pantalla del PC solo se puede adjuntar desde el PC.")
        try:
            return {"id": imagenes.guardar(imagenes.capturar())}
        except imagenes.ErrorImagen as exc:
            raise HTTPException(503, str(exc)) from None

    @router.get("/imagenes/{id_}")
    def ver(id_: str) -> Any:
        archivo = imagenes.ruta(id_)
        if archivo is None:
            raise HTTPException(404, "Esa imagen ya no está guardada.")
        return FileResponse(archivo, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @router.delete("/imagenes/{id_}")
    def quitar(id_: str) -> dict[str, bool]:
        return {"borrada": imagenes.borrar(id_)}
