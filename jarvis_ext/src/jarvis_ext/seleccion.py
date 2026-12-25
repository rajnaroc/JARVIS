"""El texto que has seleccionado en otro programa (bandeja.py), de camino a la ventana de JARVIS.

Se queda en memoria hasta que la ventana lo recoge, una sola vez, o pasan dos minutos. No se guarda en el disco ni aparece en
ninguna dirección, y solo se manda y se recoge desde este PC.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from fastapi import Body, Depends, HTTPException, Request  # aquí: FastAPI lee las anotaciones como texto

MAX_LETRAS = 12_000  # unas 4.000 palabras de contexto, de las 16.384 que caben
CADUCA_S = 120.0
RECORTADO = "\n[…recortado: era más largo]"


class Buzon:
    def __init__(self) -> None:
        self._candado = threading.Lock()
        self._texto, self._momento = "", 0.0

    def dejar(self, texto: str) -> None:
        texto = texto.replace("\r\n", "\n").strip()
        if len(texto) > MAX_LETRAS:
            texto = texto[:MAX_LETRAS] + RECORTADO
        with self._candado:
            self._texto, self._momento = texto, time.monotonic()

    def recoger(self) -> str | None:
        with self._candado:
            texto, self._texto = self._texto, ""
            return texto if texto and time.monotonic() - self._momento < CADUCA_S else None


def anadir_rutas(router: Any, buzon: Buzon | None = None) -> None:
    buzon = buzon or Buzon()

    def solo_aqui(request: Request) -> None:
        if getattr(request.state, "dispositivo", None) is not None:
            raise HTTPException(403, "El texto seleccionado solo se ve en el PC.")

    @router.post("/seleccion", dependencies=[Depends(solo_aqui)])
    def dejar(texto: str = Body(embed=True, max_length=5_000_000)) -> dict[str, bool]:
        buzon.dejar(texto)
        return {"hecho": True}

    # POST y no GET: así otra página abierta en el navegador no puede hacer que se pierda (remoto.Puerta).
    @router.post("/seleccion/recoger", dependencies=[Depends(solo_aqui)])
    def recoger() -> dict[str, str | None]:
        return {"texto": buzon.recoger()}
