"""Gemini, opcional y aparte: solo ve la conversación que escribes con él.

Tiene su propia ruta y no pasa por los motores, los agentes ni la memoria de OpenJarvis (`solo_local.py` sigue
puesto). Así no hay camino por el que un archivo, un recuerdo o una herramienta acaben en Google.

    jarvisx nube           estado
    jarvisx nube clave     guarda la clave de Google AI Studio en el Administrador de credenciales de Windows
    jarvisx nube quitar    la borra
"""

from __future__ import annotations

import ctypes
import datetime as dt
import getpass
import json
import logging
import sys
import threading
from collections.abc import AsyncIterator
from ctypes import wintypes
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from jarvis_ext.config import NubeConfig
from jarvis_ext.voz import INSTRUCCION

log = logging.getLogger(__name__)

# Fija a propósito: si se pudiera configurar, la clave podría acabar en otro servidor.
API = "https://generativelanguage.googleapis.com/v1beta/openai"
PREFIJO = "nube/"
CREDENCIAL = "JARVIS/gemini"
# El razonamiento de Gemini también gasta de este límite.
MIN_TOKENS = 8192
# Con el plan gratis, Google deja a veces la petición en espera sin contestar (visto el 14-dic-2026: más de 120 s).
ESPERA_S = 60

INSTRUCCIONES = (
    "Eres JARVIS, un asistente personal. Responde en español, con utilidad, concisión y exactitud. Ahora respondes con "
    "{modelo}, de Google, a través de internet; si te lo preguntan, dilo. En este modo no tienes herramientas: no "
    "ves ni tocas el ordenador, los archivos, la memoria ni internet. Nunca digas que has hecho algo en el ordenador. "
    "Si te piden algo así, di que hay que elegir el modelo local. Hoy es {fecha}."
)


POR_VOZ = " " + INSTRUCCION


class ErrorNube(RuntimeError):
    """Fallo con un texto que se le puede enseñar al usuario."""


# ── Clave ────────────────────────────────────────────────────────────────────


class _Credencial(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


_GENERICA, _ESTE_EQUIPO, _NO_ENCONTRADA = 1, 2, 1168


def _advapi() -> Any:
    dll = ctypes.WinDLL("advapi32", use_last_error=True)
    dll.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.POINTER(ctypes.POINTER(_Credencial))]
    dll.CredWriteW.argtypes = [ctypes.POINTER(_Credencial), wintypes.DWORD]
    dll.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    dll.CredFree.argtypes = [ctypes.c_void_p]
    dll.CredFree.restype = None
    return dll


def leer_clave(nombre: str = CREDENCIAL) -> str | None:
    dll, p = _advapi(), ctypes.POINTER(_Credencial)()
    if not dll.CredReadW(nombre, _GENERICA, 0, ctypes.byref(p)):
        if ctypes.get_last_error() == _NO_ENCONTRADA:
            return None
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(p.contents.CredentialBlob, p.contents.CredentialBlobSize).decode()
    finally:
        dll.CredFree(p)


def guardar_clave(clave: str, nombre: str = CREDENCIAL) -> None:
    datos = clave.encode()
    blob = (ctypes.c_ubyte * len(datos)).from_buffer_copy(datos)
    c = _Credencial(Type=_GENERICA, TargetName=nombre, CredentialBlobSize=len(datos), CredentialBlob=blob,
                    Persist=_ESTE_EQUIPO, UserName="JARVIS")
    if not _advapi().CredWriteW(ctypes.byref(c), 0):
        raise ctypes.WinError(ctypes.get_last_error())


def borrar_clave(nombre: str = CREDENCIAL) -> bool:
    if _advapi().CredDeleteW(nombre, _GENERICA, 0):
        return True
    if ctypes.get_last_error() == _NO_ENCONTRADA:
        return False
    raise ctypes.WinError(ctypes.get_last_error())


# ── Límite diario ────────────────────────────────────────────────────────────


class Contador:
    """Peticiones de hoy. Evita un gasto sorpresa si el proyecto de Google tuviera la facturación activada."""

    def __init__(self, ruta: Path, maximo: int) -> None:
        self.ruta, self.maximo, self._cerrojo = ruta, maximo, threading.Lock()

    def hoy(self) -> int:
        try:
            d = json.loads(self.ruta.read_text(encoding="utf-8"))
            return int(d["peticiones"]) if d["dia"] == dt.date.today().isoformat() else 0
        except (OSError, ValueError, KeyError, TypeError):
            return 0

    def sumar(self) -> None:
        with self._cerrojo:
            n = self.hoy()
            if n >= self.maximo:
                raise ErrorNube(f"Has llegado al límite de {self.maximo} peticiones de hoy "
                                "(max_dia en jarvis.toml). El modelo local sigue disponible.")
            self.ruta.write_text(json.dumps({"dia": dt.date.today().isoformat(), "peticiones": n + 1}), encoding="utf-8")


# ── Gemini ───────────────────────────────────────────────────────────────────


def _cliente() -> httpx.AsyncClient:
    # trust_env=False: ni proxys ni .netrc del entorno. httpx no sigue redirecciones si no se le pide.
    return httpx.AsyncClient(timeout=httpx.Timeout(ESPERA_S, connect=10), trust_env=False)


def explicar(codigo: int, cuerpo: str) -> str:
    """El error de Google, en claro. Nunca se enseña su texto: podría repetir datos de la petición."""
    if codigo == 429:
        return ("Se ha agotado el cupo de Gemini por ahora. Espera un minuto; si sigue igual, es el cupo del día. "
                "Prueba otro modelo de Gemini o el modelo local.")
    if codigo in (401, 403) or "api key" in cuerpo.lower() or "API_KEY" in cuerpo:
        return "Google no acepta la clave de Gemini. Crea otra en AI Studio y guárdala con: jarvisx nube clave"
    if codigo == 404:
        return "Google ya no ofrece ese modelo de Gemini. Elige otro."
    if codigo >= 500:
        return "Gemini está saturado o caído. Prueba en un rato o usa el modelo local."
    return f"Gemini ha rechazado la petición (error {codigo})"


def modelos_de(clave: str) -> set[str]:
    """Modelos que admite esa clave. Sirve también para comprobarla: no gasta cupo de respuestas."""
    try:
        with httpx.Client(timeout=20, trust_env=False) as c:
            r = c.get(f"{API}/models", headers={"Authorization": f"Bearer {clave}"})
    except httpx.HTTPError as exc:
        raise ErrorNube(f"No se ha podido conectar con Google ({type(exc).__name__})") from None
    if r.status_code != 200:
        raise ErrorNube(explicar(r.status_code, r.text))
    return {m["id"].removeprefix("models/") for m in r.json().get("data", [])}


class Turno(BaseModel):
    # Sin «system» ni «tool»: por aquí no puede viajar el resultado de una herramienta.
    role: Literal["user", "assistant"]
    content: str = Field(max_length=200_000)


class Peticion(BaseModel):
    model: str
    messages: list[Turno] = Field(min_length=1, max_length=400)
    voz: bool = False  # la respuesta se va a leer en alto
    max_tokens: int = Field(default=MIN_TOKENS, ge=1, le=65_536)


def cuerpo(p: Peticion, modelo: str) -> dict[str, Any]:
    sistema = INSTRUCCIONES.format(modelo=modelo, fecha=dt.date.today().strftime("%d-%m-%Y"))
    if p.voz:
        sistema += POR_VOZ
    return {
        "model": modelo,
        "messages": [{"role": "system", "content": sistema}, *(m.model_dump() for m in p.messages)],
        "max_tokens": max(p.max_tokens, MIN_TOKENS),
        "stream": True,
        "stream_options": {"include_usage": True},
    }


_FINALES = {
    "length": "\n\n*(Cortado: ha llegado al límite de longitud.)*",
    "content_filter": "\n\n*({servicio} ha cortado la respuesta por su filtro de contenido.)*",
}


async def abrir(p: Peticion, modelo: str, clave: str) -> tuple[httpx.AsyncClient, httpx.Response]:
    """Conecta y comprueba que Google acepta, antes de empezar a contestar a la web."""
    cliente = _cliente()
    try:
        r = await cliente.send(
            cliente.build_request("POST", f"{API}/chat/completions", json=cuerpo(p, modelo),
                                  headers={"Authorization": f"Bearer {clave}"}), stream=True)
        if r.status_code != 200:
            raise ErrorNube(explicar(r.status_code, (await r.aread()).decode(errors="replace")))
        return cliente, r
    except httpx.ReadTimeout:
        await cliente.aclose()
        raise ErrorNube(f"{modelo} no ha contestado en {ESPERA_S} s: Google está saturado. Prueba con Gemini 3.5 Flash "
                        "Lite o con el modelo local.") from None
    except httpx.HTTPError as exc:
        await cliente.aclose()
        raise ErrorNube(f"No se ha podido conectar con Google ({type(exc).__name__}). ¿Hay internet?") from None
    except BaseException:
        await cliente.aclose()
        raise


def _trozo(texto: str = "", **mas: Any) -> str:
    final = mas.pop("final", None)
    return "data: " + json.dumps({
        "object": "chat.completion.chunk",
        "choices": [{"index": 0, "delta": {"content": texto} if texto else {}, "finish_reason": final}], **mas,
    }, ensure_ascii=False) + "\n\n"


async def repetir(cliente: httpx.AsyncClient, r: httpx.Response, motor: str = "gemini",
                  servicio: str = "Google") -> AsyncIterator[str]:
    """Pasa a la web solo el texto. El final va una vez, con el consumo, porque la web deja de leer ahí."""
    uso, final = None, None
    try:
        async for linea in r.aiter_lines():
            if not linea.startswith("data: ") or linea == "data: [DONE]":
                continue
            d = json.loads(linea[6:])
            uso = d.get("usage") or uso
            for e in d.get("choices") or []:
                if texto := (e.get("delta") or {}).get("content"):
                    yield _trozo(texto)
                final = e.get("finish_reason") or final
        if final is None:
            yield _trozo(f"\n\n*(La conexión con {servicio} se ha cortado: puede faltar el final.)*")
        elif final in _FINALES:
            yield _trozo(_FINALES[final].format(servicio=servicio))
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("%s: respuesta cortada (%s)", servicio, type(exc).__name__)
        yield _trozo(f"\n\n*(La conexión con {servicio} se ha cortado: puede faltar el final.)*")
    finally:
        await r.aclose()
        await cliente.aclose()
    yield _trozo(final="stop", telemetry={"engine": motor}, **({"usage": uso} if uso else {}))
    yield "data: [DONE]\n\n"


def anadir_rutas(router: Any, cfg: NubeConfig, contador: Contador) -> None:
    from fastapi import HTTPException
    from fastapi.responses import StreamingResponse

    @router.get("/nube")
    def estado() -> dict[str, Any]:
        lista = cfg.activa and leer_clave() is not None
        return {"activa": cfg.activa, "lista": lista, "modelos": [PREFIJO + m for m in cfg.modelos] if lista else [],
                "hoy": contador.hoy(), "max_dia": cfg.max_dia}

    @router.post("/nube/chat")
    async def chat(p: Peticion) -> Any:
        modelo = p.model.removeprefix(PREFIJO)
        if not cfg.activa:
            raise HTTPException(403, "Gemini está desactivado ([nube] activa en jarvis.toml)")
        if modelo not in cfg.modelos:
            raise HTTPException(400, "Ese modelo no está en [nube] modelos de jarvis.toml")
        clave = leer_clave()
        if clave is None:
            raise HTTPException(409, "Falta la clave de Gemini. Guárdala con: jarvisx nube clave")
        try:
            contador.sumar()
            cliente, r = await abrir(p, modelo, clave)
        except ErrorNube as exc:
            raise HTTPException(502, str(exc)) from None
        return StreamingResponse(repetir(cliente, r), media_type="text/event-stream")


# ── Consola ──────────────────────────────────────────────────────────────────


def main(cfg: NubeConfig, argv: list[str]) -> None:
    orden = argv[0] if argv else "estado"
    if orden == "clave" and len(argv) == 1:
        if not sys.stdin.isatty():  # getpass la enseñaría en pantalla
            raise SystemExit("Ejecútalo en una terminal, para que la clave no se vea")
        clave = getpass.getpass("Pega la clave de Google AI Studio (no se verá) y pulsa Enter: ").strip()
        if not clave:
            raise SystemExit("Sin clave: no se ha cambiado nada")
        try:
            disponibles = modelos_de(clave)
        except ErrorNube as exc:
            raise SystemExit(f"No se ha guardado. {exc}") from None
        guardar_clave(clave)
        print("Clave correcta y guardada en el Administrador de credenciales de Windows.")
        if faltan := [m for m in cfg.modelos if m not in disponibles]:
            print("Tu clave no ofrece estos modelos de jarvis.toml:", ", ".join(faltan))
    elif orden == "quitar" and len(argv) == 1:
        print("Clave borrada de este PC. Para anularla del todo, bórrala también en AI Studio." if borrar_clave()
              else "No había ninguna clave guardada")
    elif orden == "estado":
        from openjarvis.core.paths import get_config_dir

        n = Contador(get_config_dir() / "nube.json", cfg.max_dia).hoy()
        print(f"Gemini: {'activado' if cfg.activa else 'desactivado'}; clave "
              f"{'guardada' if leer_clave() else 'sin poner (jarvisx nube clave)'}; hoy {n} de {cfg.max_dia} peticiones")
    else:
        raise SystemExit("uso: jarvisx nube [estado | clave | quitar]")
