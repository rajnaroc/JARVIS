"""FreeLLMAPI, opcional y aparte: modelos gratis de varias empresas, a través de un programa de este PC.

Mismas reglas que Gemini (nube.py): ruta propia, solo la conversación y solo si lo eliges. Además, hay que saber a qué
empresa llega cada mensaje, y FreeLLMAPI recién instalado activa él solo proveedores anónimos. Por eso, si
[freellmapi] proveedores es una lista de empresas:

- Solo se pide el perfil `auto:jarvis`, el que tú montas en su panel. Si no existe, FreeLLMAPI da error; nunca `auto`.
- Cada respuesta dice qué empresas han recibido el mensaje. Si alguna no está en [freellmapi] proveedores, la respuesta
  no se enseña y no se manda nada más hasta que lo arregles y lo desbloquees.

Con proveedores = ["*"] vale cualquier empresa activa en su panel: sin perfil ni bloqueo, y se puede elegir cada modelo.
Debajo de cada respuesta sigue poniendo quién ha contestado. Además, la voz puede pedir `nube/freellmapi/voz`: los
modelos de [freellmapi] voz por orden; si ninguno contesta, la ventana pregunta al modelo local.

    jarvisx freellmapi               estado
    jarvisx freellmapi clave         guarda su clave en el Administrador de credenciales de Windows
    jarvisx freellmapi quitar        la borra
    jarvisx freellmapi desbloquear   tras corregir el perfil en su panel
"""

from __future__ import annotations

import datetime as dt
import getpass
import json
import logging
import os
import re
import socket
import sys
from pathlib import Path
from typing import Any

import httpx

from jarvis_ext.config import FreeLLMAPIConfig
from jarvis_ext.nube import (ESPERA_S, MIN_TOKENS, POR_VOZ, Contador, ErrorNube, Peticion, borrar_clave, guardar_clave,
                             leer_clave, repetir)

log = logging.getLogger(__name__)

# La aplicación de la Microsoft Store, firmada.
PROGRAMA = r"shell:AppsFolder\TashAhmed.FreeLLMAPI_6nczed04ys4da!FreeLLMAPI"
# Fija a propósito: la clave y la conversación solo se entregan al programa de este PC.
API = "http://127.0.0.1:31415/v1"
PERFIL = "auto:jarvis"
MODELO = "nube/freellmapi"
# Al hablarle: los modelos de [freellmapi] voz, uno tras otro hasta que alguno conteste.
VOZ = f"{MODELO}/voz"
TODAS = "*"
CREDENCIAL = "JARVIS/freellmapi"
# Respuestas que repite FreeLLMAPI sin volver a preguntar a nadie.
_REPETIDAS = frozenset({"cache", "idempotency"})

INSTRUCCIONES = (
    "Eres JARVIS, un asistente personal. Responde en español, con utilidad, concisión y exactitud. Ahora respondes con un "
    "modelo gratuito, a través de FreeLLMAPI y de internet; si te lo preguntan, dilo. En este modo no tienes herramientas: "
    "no ves ni tocas el ordenador, los archivos, la memoria ni internet. Nunca digas que has hecho algo en el ordenador. "
    "Si te piden algo así, di que hay que elegir el modelo local. Hoy es {fecha}."
)


class Cerrado(ErrorNube):
    """El programa no está abierto: no vale la pena probar otro modelo."""


class Rechazo(ErrorNube):
    """Ese modelo no ha podido. `espera_s`: cuándo dice FreeLLMAPI que vuelve, si lo dice."""

    def __init__(self, texto: str, codigo: int, espera_s: float | None = None) -> None:
        super().__init__(texto)
        self.codigo, self.espera_s = codigo, espera_s


_VUELVE = re.compile(r"back in about (\d+) (second|minute|hour)")


def _cuando_vuelve(r: httpx.Response) -> float | None:
    if r.headers.get("retry-after", "").isdigit():
        return float(r.headers["retry-after"])
    m = _VUELVE.search(r.text[:2000])
    return float(m[1]) * {"second": 1, "minute": 60, "hour": 3600}[m[2]] if m else None


def _cliente() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(ESPERA_S, connect=5), trust_env=False)


# ── Programa ─────────────────────────────────────────────────────────────────


def en_marcha() -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", 31415)) == 0


def abrir_programa(cfg: FreeLLMAPIConfig) -> bool:
    """Abre FreeLLMAPI si se usa y está cerrado. No espera, y si falla JARVIS se abre igual. No se cierra con JARVIS."""
    try:
        if not (cfg.activa and cfg.abrir_con_jarvis) or leer_clave(CREDENCIAL) is None or en_marcha():
            return False
        os.startfile(PROGRAMA)
        return True
    except OSError as exc:
        log.warning("no se ha podido abrir FreeLLMAPI: %s", exc)
        return False


# ── Bloqueo ──────────────────────────────────────────────────────────────────


class Bloqueo:
    """Empresas no permitidas que han recibido un mensaje. Dura hasta que lo quitas tú, aunque se reinicie JARVIS."""

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta

    def leer(self) -> list[str]:
        try:
            return [str(x) for x in json.loads(self.ruta.read_text(encoding="utf-8"))]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, TypeError):
            return ["desconocido"]  # si no se puede leer, mejor cerrado

    def poner(self, empresas: list[str]) -> None:
        self.ruta.write_text(json.dumps(sorted({*self.leer(), *empresas})), encoding="utf-8")

    def quitar(self) -> None:
        self.ruta.unlink(missing_ok=True)


def _aviso(empresas: list[str]) -> str:
    return (f"FreeLLMAPI ha enviado un mensaje a {', '.join(empresas)}, que no está en tu lista, así que no se le manda nada "
            "más. Quita esa empresa del perfil «jarvis» en su panel y ejecuta: jarvisx freellmapi desbloquear")


def _limpio(x: str) -> str:
    return re.sub(r"[^\w.:/@-]", "", x)[:80]


def empresas_de(r: httpx.Response) -> list[str]:
    """Quién ha recibido el mensaje: la que ha contestado y las que fallaron antes."""
    via = r.headers.get("x-routed-via", "")
    partes = [p for p in r.headers.get("x-fallback-trail", "").split(";") if p.strip()]
    if via not in _REPETIDAS and (via or r.status_code == 200):
        partes.append(via)
    return list(dict.fromkeys(_limpio(p.strip().split("/")[0].lower()) or "desconocido" for p in partes))


# ── Modelos ──────────────────────────────────────────────────────────────────


def catalogo(clave: str, espera_s: float = 20) -> list[dict[str, Any]]:
    """Lo que ofrece el programa. Sirve para comprobar la clave: no gasta cupo ni manda nada a internet."""
    try:
        with httpx.Client(timeout=espera_s, trust_env=False) as c:
            r = c.get(f"{API}/models", headers={"Authorization": f"Bearer {clave}"})
    except httpx.HTTPError:
        raise ErrorNube("FreeLLMAPI no está abierto. Ábrelo desde el menú Inicio.") from None
    if r.status_code != 200:
        raise ErrorNube(explicar(r.status_code))
    return [m for m in r.json().get("data", []) if isinstance(m.get("id"), str)]


# ── Conversación ─────────────────────────────────────────────────────────────


def modelo_de(pedido: str, todas: bool) -> str | None:
    """Lo que se le pide a FreeLLMAPI. None: no está permitido.

    Un modelo suelto puede servirlo más de una empresa, así que con una lista de empresas solo vale el perfil.
    """
    if pedido == MODELO:
        return "auto" if todas else PERFIL
    suelto = pedido.removeprefix(f"{MODELO}/")
    return suelto if todas and suelto and suelto != pedido else None


def cuerpo(p: Peticion, modelo: str) -> dict[str, Any]:
    sistema = INSTRUCCIONES.format(fecha=dt.date.today().strftime("%d-%m-%Y")) + (POR_VOZ if p.voz else "")
    return {
        "model": modelo,
        "messages": [{"role": "system", "content": sistema}, *(m.model_dump() for m in p.messages)],
        "max_tokens": min(p.max_tokens, MIN_TOKENS),  # muchos modelos gratis no admiten más
        "stream": True,
        "stream_options": {"include_usage": True},
    }


def explicar(codigo: int, modelo: str = PERFIL) -> str:
    """El error, en claro. No se enseña el texto de FreeLLMAPI: podría repetir datos de la petición."""
    if codigo in (400, 404) and modelo != PERFIL:
        return "FreeLLMAPI no puede usar ese modelo ahora. Elige otro, o mira en su panel si tiene clave y está activo."
    if codigo == 400:
        return ("FreeLLMAPI no ha aceptado la petición. Comprueba en su panel que existe el perfil «jarvis» y que tiene "
                "modelos activos.")
    if codigo in (401, 403):
        return "FreeLLMAPI no acepta la clave. Cópiala otra vez de su panel y guárdala con: jarvisx freellmapi clave"
    if codigo in (429, 503):
        return "Se ha agotado el cupo gratis por ahora. Prueba otro modelo, espera un rato o usa el modelo local."
    return f"FreeLLMAPI no ha podido responder (error {codigo}). Prueba en un rato o usa el modelo local."


async def abrir(peticion: dict[str, Any], clave: str, permitidas: list[str],
                bloqueo: Bloqueo) -> tuple[httpx.AsyncClient, httpx.Response]:
    """Conecta, y mira a quién le ha llegado antes de enseñar nada."""
    cliente = _cliente()
    try:
        r = await cliente.send(cliente.build_request(
            "POST", f"{API}/chat/completions", json=peticion, headers={"Authorization": f"Bearer {clave}"}), stream=True)
        if TODAS not in permitidas and (malas := [e for e in empresas_de(r) if e not in permitidas]):
            bloqueo.poner(malas)
            raise ErrorNube(_aviso(malas))
        if r.status_code != 200:
            await r.aread()
            raise Rechazo(explicar(r.status_code, str(peticion["model"])), r.status_code, _cuando_vuelve(r))
        return cliente, r
    except httpx.ConnectError:
        await cliente.aclose()
        raise Cerrado("FreeLLMAPI no está abierto. Ábrelo desde el menú Inicio, o usa el modelo local.") from None
    except httpx.ReadTimeout:
        await cliente.aclose()
        raise ErrorNube(f"FreeLLMAPI no ha contestado en {ESPERA_S} s. Prueba en un rato o usa el modelo local.") from None
    except httpx.HTTPError as exc:
        await cliente.aclose()
        raise ErrorNube(f"Ha fallado la conexión con FreeLLMAPI ({type(exc).__name__})") from None
    except BaseException:
        await cliente.aclose()
        raise


def anadir_rutas(router: Any, cfg: FreeLLMAPIConfig, contador: Contador, bloqueo: Bloqueo) -> None:
    from fastapi import HTTPException
    from fastapi.responses import StreamingResponse

    todas = TODAS in cfg.proveedores

    def bloqueadas() -> list[str]:
        return [] if todas else bloqueo.leer()

    @router.get("/freellmapi")
    def estado() -> dict[str, Any]:
        malas, clave = bloqueadas(), leer_clave(CREDENCIAL) if cfg.activa else None
        sueltos: list[str] = []
        aviso = None
        if clave and todas:
            try:
                # «execution_status» solo lo llevan los modelos de verdad; sin él van los alias y las mezclas.
                sueltos = [m["id"] for m in catalogo(clave, 5) if m.get("available") is True and "execution_status" in m]
            except ErrorNube as exc:
                aviso = str(exc)
        return {"activa": cfg.activa, "lista": clave is not None, "aviso": aviso,
                "voz": VOZ if cfg.activa and clave and todas and cfg.voz else None,
                "modelos": [MODELO, *(f"{MODELO}/{m}" for m in dict.fromkeys(sueltos))],
                "proveedores": cfg.proveedores, "bloqueo": _aviso(malas) if malas else None,
                "hoy": contador.hoy(), "max_dia": cfg.max_dia}

    @router.post("/freellmapi/chat")
    async def chat(p: Peticion) -> Any:
        if not cfg.activa:
            raise HTTPException(403, "FreeLLMAPI está desactivado ([freellmapi] activa en jarvis.toml)")
        if p.model == VOZ:
            if not (todas and cfg.voz):
                raise HTTPException(400, "La voz no tiene modelos en la nube ([freellmapi] voz en jarvis.toml)")
            modelos = cfg.voz
        elif (modelo := modelo_de(p.model, todas)) is None:
            raise HTTPException(400, "Ese modelo no está permitido ([freellmapi] proveedores en jarvis.toml)")
        else:
            modelos = [modelo]
        if malas := bloqueadas():
            raise HTTPException(409, _aviso(malas))
        clave = leer_clave(CREDENCIAL)
        if clave is None:
            raise HTTPException(409, "Falta la clave de FreeLLMAPI. Guárdala con: jarvisx freellmapi clave")
        try:
            contador.sumar()
        except ErrorNube as exc:
            raise HTTPException(502, str(exc)) from None
        for i, modelo in enumerate(modelos):
            try:
                cliente, r = await abrir(cuerpo(p, modelo), clave, cfg.proveedores, bloqueo)
                break
            except ErrorNube as exc:
                if i == len(modelos) - 1 or isinstance(exc, Cerrado):
                    raise HTTPException(502, str(exc)) from None
                log.info("FreeLLMAPI: %s no ha podido, pruebo con %s", modelo, modelos[i + 1])
        motor = f"FreeLLMAPI: {_limpio(r.headers.get('x-routed-via', ''))}"
        return StreamingResponse(repetir(cliente, r, motor, "FreeLLMAPI"), media_type="text/event-stream")


# ── Consola ──────────────────────────────────────────────────────────────────


def main(cfg: FreeLLMAPIConfig, argv: list[str]) -> None:
    from openjarvis.core.paths import get_config_dir

    orden = argv[0] if len(argv) == 1 else "estado" if not argv else ""
    bloqueo = Bloqueo(get_config_dir() / "freellmapi-bloqueo.json")
    if orden == "clave":
        if not sys.stdin.isatty():  # getpass la enseñaría en pantalla
            raise SystemExit("Ejecútalo en una terminal, para que la clave no se vea")
        clave = getpass.getpass("Pega la clave de FreeLLMAPI (no se verá) y pulsa Enter: ").strip()
        if not clave:
            raise SystemExit("Sin clave: no se ha cambiado nada")
        try:
            ofrece = {m["id"] for m in catalogo(clave)}
        except ErrorNube as exc:
            raise SystemExit(f"No se ha guardado. {exc}") from None
        guardar_clave(clave, CREDENCIAL)
        print("Clave correcta y guardada en el Administrador de credenciales de Windows.")
        if TODAS not in cfg.proveedores and PERFIL not in ofrece:
            print("Falta el perfil «jarvis»: créalo en el panel de FreeLLMAPI solo con modelos de:", ", ".join(cfg.proveedores))
    elif orden == "quitar":
        print("Clave borrada de JARVIS" if borrar_clave(CREDENCIAL) else "No había ninguna clave guardada")
    elif orden == "desbloquear":
        bloqueo.quitar()
        print("Desbloqueado. Si vuelve a contestar una empresa que no esté en tu lista, se bloqueará otra vez.")
    elif orden == "estado":
        n = Contador(get_config_dir() / "freellmapi.json", cfg.max_dia).hoy()
        print(f"FreeLLMAPI: {'activado' if cfg.activa else 'desactivado'}; clave "
              f"{'guardada' if leer_clave(CREDENCIAL) else 'sin poner (jarvisx freellmapi clave)'}; hoy {n} de {cfg.max_dia} "
              f"peticiones; empresas permitidas: {'todas' if TODAS in cfg.proveedores else ', '.join(cfg.proveedores)}")
        if TODAS not in cfg.proveedores and (malas := bloqueo.leer()):
            print(_aviso(malas))
    else:
        raise SystemExit("uso: jarvisx freellmapi [estado | clave | quitar | desbloquear]")
