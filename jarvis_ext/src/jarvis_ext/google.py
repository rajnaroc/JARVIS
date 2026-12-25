"""Gmail y Google Calendar, solo para leer.

El acceso de Google que trae OpenJarvis pide permiso para modificar el correo y el calendario, y guarda las llaves en un
archivo sin cifrar. Aquí se piden solo los dos permisos de lectura: aunque JARVIS fallara, Google rechazaría enviar,
borrar o cambiar nada. La llave va en el Administrador de credenciales de Windows.

    jarvisx google            estado
    jarvisx google conectar   pide el cliente de Google Cloud y abre el navegador para dar permiso
    jarvisx google quitar     anula el permiso en Google y borra la llave
"""

from __future__ import annotations

import base64
import getpass
import hashlib
import json
import re
import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from jarvis_ext import nube

CREDENCIAL = "JARVIS/google"
PERMISOS = ("https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/calendar.readonly")

# Fijas a propósito: si se pudieran configurar, la llave podría acabar en otro servidor.
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CALENDARIO = "https://www.googleapis.com/calendar/v3"
_ENTRAR = "https://accounts.google.com/o/oauth2/v2/auth"
_LLAVES = "https://oauth2.googleapis.com/token"
_ANULAR = "https://oauth2.googleapis.com/revoke"

ESPERA_S = 20
ESPERA_PERMISO_S = 300


class ErrorGoogle(RuntimeError):
    """Fallo con un texto que se le puede enseñar al usuario. Nunca lleva la llave."""


class SinConectar(ErrorGoogle):
    """El usuario no ha dado permiso todavía."""


# ── Llave ────────────────────────────────────────────────────────────────────

_cerrojo = threading.Lock()
_acceso: tuple[str, float] = ("", 0.0)  # la de una hora: solo en memoria


def _guardada() -> dict[str, str] | None:
    texto = nube.leer_clave(CREDENCIAL)
    if not texto:
        return None
    try:
        d = json.loads(texto)
        return d if all(d.get(k) for k in ("id", "secreto", "renovar")) else None
    except (ValueError, AttributeError):
        return None


def _pedir_llaves(datos: dict[str, str]) -> dict[str, Any]:
    try:
        r = httpx.post(_LLAVES, data=datos, timeout=ESPERA_S)
        cuerpo = r.json()
    except (httpx.HTTPError, ValueError):
        raise ErrorGoogle("No se ha podido hablar con Google. Comprueba la conexión") from None
    if not isinstance(cuerpo, dict):
        cuerpo = {}
    if r.is_success and cuerpo.get("access_token"):
        return cuerpo
    error = str(cuerpo.get("error") or r.status_code)
    if error == "invalid_grant":
        raise ErrorGoogle("El permiso de Google ha caducado o se ha anulado. Se vuelve a conectar en la página «Conexiones»")
    if error in ("invalid_client", "unauthorized_client"):
        raise ErrorGoogle("Google no reconoce el cliente. Revisa el ID y el secreto en la página «Conexiones»")
    raise ErrorGoogle(f"Google no ha dado acceso ({error[:60]})")


def _llave(renovar: bool = False) -> str:
    global _acceso
    with _cerrojo:
        if not renovar and _acceso[0] and time.monotonic() < _acceso[1]:
            return _acceso[0]
        g = _guardada()
        if g is None:
            raise SinConectar("El correo y el calendario de Google no están conectados. Se conectan en la página «Conexiones»")
        c = _pedir_llaves({"client_id": g["id"], "client_secret": g["secreto"], "refresh_token": g["renovar"],
                           "grant_type": "refresh_token"})
        _acceso = (str(c["access_token"]), time.monotonic() + float(c.get("expires_in") or 3600) - 60)
        return _acceso[0]


def _olvidar() -> None:
    global _acceso
    with _cerrojo:
        _acceso = ("", 0.0)


def pedir(url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Única salida hacia Google con la llave. Solo GET y solo a las dos direcciones de arriba."""
    if not url.startswith((GMAIL + "/", CALENDARIO + "/")):
        raise ErrorGoogle("Dirección no permitida")
    for renovar in (False, True):
        try:
            r = httpx.get(url, params=params, headers={"Authorization": f"Bearer {_llave(renovar)}"}, timeout=ESPERA_S)
        except httpx.HTTPError:
            raise ErrorGoogle("No se ha podido hablar con Google. Comprueba la conexión") from None
        if r.status_code != 401:
            break
    if r.is_success:
        try:
            return dict(r.json())
        except (ValueError, TypeError):
            raise ErrorGoogle("Google ha contestado algo que no se entiende") from None
    if r.status_code == 403 and ("accessNotConfigured" in r.text or "SERVICE_DISABLED" in r.text):
        raise ErrorGoogle(f"Falta activar {'Gmail API' if url.startswith(GMAIL) else 'Google Calendar API'} en tu "
                          "proyecto de Google Cloud")
    if r.status_code == 404:
        raise ErrorGoogle("No existe")
    if r.status_code == 429:
        raise ErrorGoogle("Demasiadas consultas seguidas a Google. Espera un minuto")
    raise ErrorGoogle(f"Google ha respondido con el error {r.status_code}")


# ── Dar permiso ──────────────────────────────────────────────────────────────

_PAGINA = ("<!doctype html><meta charset=utf-8><title>JARVIS</title><body style='font-family:system-ui;text-align:center;"
           "padding:60px'><h2>{}</h2><p>Ya puedes cerrar esta pestaña y volver a JARVIS.</p>")


class _Vuelta(HTTPServer):
    """Espera en este PC la respuesta del navegador. Solo vale la que lleva nuestro `state`."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Peticion)
        self.estado, self.codigo, self.error = secrets.token_urlsafe(24), "", ""
        self.timeout = 1

    def esperar(self, segundos: float, parar: threading.Event | None = None) -> str:
        limite = time.monotonic() + segundos
        while not (self.codigo or self.error):
            if time.monotonic() > limite:
                raise ErrorGoogle("No ha llegado el permiso a tiempo. Vuelve a intentarlo")
            if parar is not None and parar.is_set():
                raise ErrorGoogle("Cancelado")
            self.handle_request()
        if self.error:
            raise ErrorGoogle("No has dado permiso" if self.error == "access_denied" else f"Google dice: {self.error[:60]}")
        return self.codigo


class _Peticion(BaseHTTPRequestHandler):
    server: _Vuelta
    timeout = 5  # una conexión que no dice nada no puede dejarlo colgado

    def do_GET(self) -> None:  # noqa: N802
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        nuestra = secrets.compare_digest(q.get("state", "").encode(), self.server.estado.encode())
        if not nuestra or not (q.get("code") or q.get("error")):
            self.send_error(400)
            return
        self.server.codigo, self.server.error = q.get("code", ""), q.get("error", "")
        texto = _PAGINA.format("Permiso recibido" if self.server.codigo else "No se ha dado permiso").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(texto)))
        self.end_headers()
        self.wfile.write(texto)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - llevaría el código a la pantalla
        pass


def dar_permiso(cliente: str, secreto: str, *, abrir: Any = None, parar: threading.Event | None = None) -> str:
    """Abre el navegador y espera el sí. Devuelve la llave de renovación."""
    prueba = secrets.token_urlsafe(64)
    reto = base64.urlsafe_b64encode(hashlib.sha256(prueba.encode()).digest()).rstrip(b"=").decode()
    with _Vuelta() as vuelta:
        direccion = f"http://127.0.0.1:{vuelta.server_port}"
        (abrir or webbrowser.open)(f"{_ENTRAR}?" + urlencode({
            "client_id": cliente, "redirect_uri": direccion, "response_type": "code", "scope": " ".join(PERMISOS),
            "access_type": "offline", "prompt": "consent", "state": vuelta.estado, "code_challenge": reto,
            "code_challenge_method": "S256"}))
        codigo = vuelta.esperar(ESPERA_PERMISO_S, parar)
    c = _pedir_llaves({"client_id": cliente, "client_secret": secreto, "code": codigo, "code_verifier": prueba,
                       "redirect_uri": direccion, "grant_type": "authorization_code"})
    dados = set(str(c.get("scope") or "").split())
    if dados != set(PERMISOS) or not c.get("refresh_token"):
        anular(str(c.get("refresh_token") or c["access_token"]))
        if dados - set(PERMISOS):
            raise ErrorGoogle("Google ha dado más permisos que los de lectura. Se han anulado y no se ha guardado nada")
        raise ErrorGoogle("Faltan permisos. Vuelve a intentarlo y marca las dos casillas: ver el correo y ver el calendario")
    return str(c["refresh_token"])


def anular(llave: str) -> bool:
    try:
        return httpx.post(_ANULAR, data={"token": llave}, timeout=ESPERA_S).is_success
    except httpx.HTTPError:
        return False


def comprobar_cliente(cliente: str, secreto: str) -> None:
    if not re.fullmatch(r"[\w-]+\.apps\.googleusercontent\.com", cliente):
        raise ErrorGoogle("Eso no es un ID de cliente: acaba en .apps.googleusercontent.com")
    if not secreto:
        raise ErrorGoogle("Falta el secreto del cliente")


def conectar(cliente: str, secreto: str, *, parar: threading.Event | None = None) -> str:
    """Pide permiso en el navegador, guarda la llave y devuelve de qué cuenta es. Si algo falla, se queda lo que hubiera antes."""
    comprobar_cliente(cliente, secreto)
    renovar = dar_permiso(cliente, secreto, parar=parar)
    antes = nube.leer_clave(CREDENCIAL)
    datos = {"id": cliente, "secreto": secreto, "renovar": renovar}
    nube.guardar_clave(json.dumps(datos), CREDENCIAL)
    _olvidar()
    try:
        cuenta_ = _comprobar()
    except ErrorGoogle:  # falta activar una de las dos API, por ejemplo
        anular(renovar)
        if antes:
            nube.guardar_clave(antes, CREDENCIAL)
        else:
            nube.borrar_clave(CREDENCIAL)
        _olvidar()
        raise
    nube.guardar_clave(json.dumps({**datos, "cuenta": cuenta_}), CREDENCIAL)
    return cuenta_


def desconectar() -> str:
    """Anula el permiso en Google y borra la llave. Devuelve qué ha pasado."""
    g = _guardada()
    anulado = g is not None and anular(g["renovar"])
    borrado = nube.borrar_clave(CREDENCIAL)
    _olvidar()
    return ("No había nada conectado" if not borrado else "Permiso anulado en Google y llave borrada" if anulado else
            "Llave borrada de este PC, pero no se ha podido anular en Google: hazlo en https://myaccount.google.com/permissions")


def conectado() -> bool:
    return _guardada() is not None


def cuenta() -> str:
    return (_guardada() or {}).get("cuenta", "")


# ── Consola ──────────────────────────────────────────────────────────────────


def _conectar() -> None:
    if not sys.stdin.isatty():  # getpass enseñaría el secreto
        raise SystemExit("Ejecútalo en una terminal, para que el secreto no se vea")
    antes = _guardada()
    cliente = input("ID de cliente" + (" (Enter: el de antes)" if antes else "") + ": ").strip()
    if not cliente and antes:
        cliente, secreto = antes["id"], antes["secreto"]
    else:
        comprobar_cliente(cliente, "todavía no")
        secreto = getpass.getpass("Secreto del cliente (no se verá): ").strip()
    print("Se abre el navegador. Elige tu cuenta y marca las dos casillas de lectura.")
    print(f"Permiso guardado en el Administrador de credenciales de Windows. {_dicho(conectar(cliente, secreto))}")


def _comprobar() -> str:
    """De quién es la cuenta. Falla si no deja leer el correo o el calendario."""
    cuenta_ = str(pedir(f"{GMAIL}/profile").get("emailAddress", "?"))
    pedir(f"{CALENDARIO}/users/me/calendarList", {"maxResults": 1})
    return cuenta_


def _dicho(cuenta_: str) -> str:
    return f"Correo y calendario conectados, solo lectura: {cuenta_}"


def main(argv: list[str]) -> None:
    orden = argv[0] if argv else "estado"
    if len(argv) > 1 or orden not in ("estado", "conectar", "quitar"):
        raise SystemExit("uso: jarvisx google [estado | conectar | quitar]")
    try:
        if orden == "conectar":
            _conectar()
        elif orden == "quitar":
            print(desconectar())
        elif _guardada() is None:
            print("Correo y calendario sin conectar (jarvisx google conectar)")
        else:
            print(_dicho(_comprobar()))
    except ErrorGoogle as exc:
        raise SystemExit(str(exc)) from None
