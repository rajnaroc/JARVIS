"""Acceso desde el móvil y otros equipos por la red privada de Tailscale.

El servidor solo escucha en 127.0.0.1. `tailscale serve` (nunca `funnel`, que lo abriría a Internet) le pasa lo que
llega por la red privada. Estar en esa red no basta: puede haber equipos de otras personas. Cada dispositivo se vincula
una vez con un código que solo se puede pedir en este PC y recibe su propia sesión, que se puede revocar.

    jarvisx movil                cómo está el acceso y qué dispositivos hay
    jarvisx movil activar        lo abre a la red privada de Tailscale
    jarvisx movil desactivar     lo cierra
    jarvisx movil vincular       da un código para un dispositivo nuevo
    jarvisx movil revocar ID     echa a un dispositivo
"""

from __future__ import annotations

import datetime as dt
import hashlib
import http.cookies
import ipaddress
import json
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

LOCALES = frozenset({"127.0.0.1", "localhost"})
COOKIE = "jarvis_dispositivo"
# Lo pone `tailscale serve`: si está, la petición no es de este PC aunque diga «localhost».
REENVIO = ("x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "forwarded", "tailscale-user-login")
# Sin sesión solo se ve la página de vincular y esto, que el móvil pide sin cookies.
ABIERTO = frozenset({"/manifest.webmanifest", "/favicon.ico", "/apple-touch-icon.png", "/pwa-192x192.png",
                     "/pwa-512x512.png"})
PROTEGIDO = ("/v1", "/api", "/metrics", "/docs", "/redoc", "/openapi.json", "/webhooks", "/health")
PUERTO = 8000
PAGINA = Path(__file__).parent / "vincular.html"

LETRAS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # sin 0/O, 1/I/L
CODIGO_LARGO = 8
CODIGO_S = 300.0
CODIGO_FALLOS = 5
SIN_USO_S = 60 * 86400.0


class ErrorRemoto(RuntimeError):
    """No se ha podido hacer, con un motivo que el usuario entiende."""


def _hash(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8", "surrogatepass")).hexdigest()


@dataclass(frozen=True, slots=True)
class Dispositivo:
    id: str
    nombre: str
    usuario: str
    creado: float
    visto: float


class Dispositivos:
    """Dispositivos vinculados y código en vigor. De los secretos solo se guarda el hash."""

    def __init__(self, ruta: Path | str, reloj: Callable[[], float] = time.time) -> None:
        self._reloj = reloj
        self._candado = threading.Lock()
        self._db = sqlite3.connect(str(ruta), check_same_thread=False, isolation_level=None, timeout=5)
        self._db.execute("CREATE TABLE IF NOT EXISTS dispositivos (id TEXT PRIMARY KEY, clave TEXT UNIQUE NOT NULL, "
                         "nombre TEXT NOT NULL, usuario TEXT NOT NULL, creado REAL NOT NULL, visto REAL NOT NULL)")
        self._db.execute("CREATE TABLE IF NOT EXISTS codigo (uno INTEGER PRIMARY KEY CHECK (uno = 1), "
                         "clave TEXT NOT NULL, caduca REAL NOT NULL, fallos INTEGER NOT NULL)")

    def cerrar(self) -> None:
        self._db.close()

    def nuevo_codigo(self) -> str:
        """Código de un solo uso. Anula el anterior."""
        codigo = "".join(secrets.choice(LETRAS) for _ in range(CODIGO_LARGO))
        with self._candado:
            self._db.execute("INSERT OR REPLACE INTO codigo VALUES (1, ?, ?, 0)",
                             (_hash(codigo), self._reloj() + CODIGO_S))
        return codigo

    def vincular(self, codigo: str, nombre: str, usuario: str = "") -> Optional[str]:
        """Gasta el código y da la clave del dispositivo, o None. Tras varios fallos el código deja de valer."""
        limpio = "".join(c for c in codigo.upper() if c.isalnum())
        with self._candado:
            self._db.execute("BEGIN IMMEDIATE")  # dos a la vez con el mismo código: solo entra uno
            try:
                fila = self._db.execute("SELECT clave, caduca, fallos FROM codigo").fetchone()
                if fila is None or fila[1] <= self._reloj() or fila[2] >= CODIGO_FALLOS:
                    return None
                if not secrets.compare_digest(fila[0], _hash(limpio)):
                    self._db.execute("UPDATE codigo SET fallos = fallos + 1")
                    return None
                self._db.execute("DELETE FROM codigo")
                clave = secrets.token_urlsafe(32)
                ahora = self._reloj()
                self._db.execute("INSERT INTO dispositivos VALUES (?, ?, ?, ?, ?, ?)", (
                    secrets.token_hex(4), _hash(clave), " ".join(nombre.split())[:40] or "Dispositivo",
                    usuario[:100], ahora, ahora))
                return clave
            finally:
                self._db.execute("COMMIT")

    def de_clave(self, clave: str) -> Optional[Dispositivo]:
        if not clave:
            return None
        ahora = self._reloj()
        with self._candado:
            fila = self._db.execute("SELECT id, nombre, usuario, creado, visto FROM dispositivos WHERE clave = ?",
                                    (_hash(clave),)).fetchone()
            if fila is None:
                return None
            d = Dispositivo(*fila)
            if ahora - d.visto > SIN_USO_S:
                self._db.execute("DELETE FROM dispositivos WHERE id = ?", (d.id,))
                return None
            if ahora - d.visto > 60:
                self._db.execute("UPDATE dispositivos SET visto = ? WHERE id = ?", (ahora, d.id))
            return d

    def lista(self) -> list[Dispositivo]:
        with self._candado:
            return [Dispositivo(*f) for f in self._db.execute(
                "SELECT id, nombre, usuario, creado, visto FROM dispositivos WHERE visto > ? ORDER BY visto DESC",
                (self._reloj() - SIN_USO_S,))]

    def revocar(self, id_: str) -> bool:
        with self._candado:
            return self._db.execute("DELETE FROM dispositivos WHERE id = ?", (id_,)).rowcount > 0


# --- Tailscale --------------------------------------------------------------

def _ejecutable() -> str:
    ruta = shutil.which("tailscale") or r"C:\Program Files\Tailscale\tailscale.exe"
    if not Path(ruta).exists():
        raise ErrorRemoto("Tailscale no está instalado en este PC")
    return ruta


def _tailscale(*args: str, espera_s: float = 20) -> str:
    try:
        r = subprocess.run([_ejecutable(), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=espera_s, stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise ErrorRemoto("Tailscale no responde. Puede estar esperando que lo permitas en su web.") from exc
    if r.returncode:
        raise ErrorRemoto(f"Tailscale ha contestado: {(r.stderr or r.stdout).strip()[:400]}")
    return r.stdout


@dataclass(frozen=True, slots=True)
class Red:
    nombre: str  # como «pc.red-ejemplo.ts.net»
    https: bool


def leer_red() -> Red:
    d = json.loads(_tailscale("status", "--json"))
    nombre = str((d.get("Self") or {}).get("DNSName") or "").rstrip(".").lower()
    if d.get("BackendState") != "Running" or not nombre:
        raise ErrorRemoto("Tailscale no está conectado")
    return Red(nombre, bool(d.get("CertDomains")))


def publicado() -> Optional[str]:
    """Dirección con la que se llega ahora a JARVIS desde la red privada, o None si está cerrado."""
    conf = json.loads(_tailscale("serve", "status", "--json") or "{}")
    if any((conf.get("AllowFunnel") or {}).values()):
        raise ErrorRemoto("Tailscale Funnel está activo: abriría este PC a Internet. Quítalo con «tailscale funnel reset»")
    for sitio, datos in (conf.get("Web") or {}).items():
        if any(str(h.get("Proxy", "")).rstrip("/").endswith(f":{PUERTO}") for h in (datos.get("Handlers") or {}).values()):
            nombre, _, puerto = sitio.rpartition(":")
            return f"https://{nombre}" if puerto == "443" else f"http://{nombre}"
    return None


SIN_HTTPS = ("Así el móvil no puede recibir avisos ni usar el micrófono: hace falta HTTPS. Se activa en "
             "https://login.tailscale.com/admin/dns («Enable HTTPS»; el nombre de este PC sale entonces en un registro público "
             "de certificados) y después se repite: jarvisx movil activar")


def activar() -> str:
    """Lo publica. Si estaba sin cifrar y Tailscale ya da certificados, lo pasa a HTTPS."""
    ya, red = publicado(), leer_red()
    if ya and (ya.startswith("https") or not red.https):
        return ya
    _tailscale("serve", "--bg", "--https=443" if red.https else "--http=80", f"http://127.0.0.1:{PUERTO}")
    if ya:
        _tailscale("serve", "--http=80", "off")
    direccion = publicado()
    if direccion is None:
        raise ErrorRemoto("Tailscale no ha publicado JARVIS")
    return direccion


def desactivar() -> bool:
    """Quita solo lo de JARVIS; otras cosas publicadas en Tailscale siguen."""
    ya = publicado()
    if ya is None:
        return False
    _tailscale("serve", "--https=443" if ya.startswith("https") else "--http=80", "off")
    if publicado() is not None:
        raise ErrorRemoto("Sigue publicado: mira «tailscale serve status»")
    return True


class Nombres:
    """Nombres de este PC en Tailscale. Se preguntan al hacer falta: Tailscale puede conectarse después."""

    def __init__(self, leer: Callable[[], Red] = leer_red, reloj: Callable[[], float] = time.monotonic) -> None:
        self._leer, self._reloj = leer, reloj
        self._candado = threading.Lock()
        self._nombres: frozenset[str] = frozenset()
        self._hasta = 0.0

    def __call__(self) -> frozenset[str]:
        with self._candado:
            if self._reloj() >= self._hasta:
                try:
                    nombre = self._leer().nombre
                    self._nombres = frozenset({nombre, nombre.split(".")[0]})
                except (ErrorRemoto, ValueError, OSError):
                    self._nombres = frozenset()
                self._hasta = self._reloj() + (300 if self._nombres else 20)
            return self._nombres


# --- puerta de entrada ------------------------------------------------------

def _sin_puerto(host: str) -> str:
    return host.rsplit(":", 1)[0].lower() if not host.endswith("]") else host


def _bucle(scope: dict[str, Any]) -> bool:
    try:
        return ipaddress.ip_address((scope.get("client") or ("",))[0]).is_loopback
    except ValueError:
        return False


def _clave(cabeceras: dict[str, str]) -> str:
    try:
        galletas: Any = http.cookies.SimpleCookie(cabeceras.get("cookie", ""))
    except http.cookies.CookieError:
        return ""
    return galletas[COOKIE].value if COOKIE in galletas else ""


def _origen_ajeno(cabeceras: dict[str, str], cambia: bool) -> bool:
    """Otra página abierta en el navegador no puede dar órdenes a JARVIS ni leer lo que contesta.

    Se compara también el puerto: la web de un proyecto en pruebas (localhost:5173) es otra página, aunque esté en este PC.
    """
    origen = cabeceras.get("origin")
    if origen is None:
        return cambia and cabeceras.get("sec-fetch-site") in ("cross-site", "same-site")
    esquema, _, resto = origen.partition("://")
    puerto = {"http": ":80", "https": ":443"}.get(esquema)
    return puerto is None or resto.lower().removesuffix(puerto) != cabeceras.get("host", "").lower().removesuffix(puerto)


class Puerta:
    """Middleware ASGI: decide quién entra, también en los WebSocket.

    Este PC (127.0.0.1, sin reenvío) entra como siempre. Lo que llega por Tailscale necesita un dispositivo vinculado.
    Cualquier otra cosa se rechaza.
    """

    def __init__(self, app: Any, dispositivos: Dispositivos, nombres: Callable[[], frozenset[str]]) -> None:
        self.app, self.dispositivos, self.nombres = app, dispositivos, nombres

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        cab: dict[str, str] = {}
        for k, v in scope["headers"]:
            nombre = k.decode("latin-1").lower()
            valor = v.decode("latin-1")
            if nombre == "host" and nombre in cab:
                return await self._no(scope, send, 400, "Petición no válida")
            cab[nombre] = f"{cab[nombre]}; {valor}" if nombre == "cookie" and nombre in cab else valor
        host = _sin_puerto(cab.get("host", ""))
        ruta = scope["path"]
        cambia = scope["type"] == "websocket" or scope["method"] not in ("GET", "HEAD", "OPTIONS")

        if "tailscale-funnel-request" in cab:
            return await self._no(scope, send, 403, "JARVIS no se usa desde Internet")
        if not any(c in cab for c in REENVIO):
            # Solo aquí: en lo reenviado, uvicorn ya ha puesto la IP del otro dispositivo.
            if not _bucle(scope):
                return await self._no(scope, send, 403, "JARVIS solo atiende a este PC y a Tailscale")
            if host not in LOCALES:  # una web que apunte su dominio a 127.0.0.1 («DNS rebinding»)
                return await self._no(scope, send, 400, "Nombre de servidor no válido")
            if _origen_ajeno(cab, cambia):
                return await self._no(scope, send, 403, "Petición de otra página")
            scope.setdefault("state", {})["dispositivo"] = None
            return await self.app(scope, receive, send)

        from starlette.concurrency import run_in_threadpool

        if host not in await run_in_threadpool(self.nombres):
            return await self._no(scope, send, 400, "Nombre de servidor no válido")
        if _origen_ajeno(cab, cambia):
            return await self._no(scope, send, 403, "Petición de otra página")
        clave = _clave(cab)
        dispositivo = self.dispositivos.de_clave(clave)
        if scope["type"] == "http":
            if ruta == "/vincular" and scope["method"] == "GET":
                return await self._pagina(scope, receive, send)
            if (ruta, scope["method"]) == ("/v1/jarvis/vincular", "POST") or ruta in ABIERTO:
                return await self.app(scope, receive, send)
            if dispositivo is None and scope["method"] == "GET" and not ruta.startswith(PROTEGIDO) \
                    and "text/html" in cab.get("accept", ""):
                return await self._pagina(scope, receive, send)
        if dispositivo is None:
            return await self._no(scope, send, 401, "Dispositivo sin vincular")
        scope.setdefault("state", {})["dispositivo"] = dispositivo
        if scope["type"] == "websocket":
            send = self._vigilar(clave, send)
        await self.app(scope, receive, send)

    def _vigilar(self, clave: str, send: Callable[[Any], Awaitable[None]]) -> Callable[[Any], Awaitable[None]]:
        """Un WebSocket abierto se corta si se revoca el dispositivo."""
        cortado = False

        async def enviar(mensaje: Any) -> None:
            nonlocal cortado
            if cortado:
                return
            if mensaje["type"] == "websocket.send" and self.dispositivos.de_clave(clave) is None:
                cortado = True
                mensaje = {"type": "websocket.close", "code": 4401}
            await send(mensaje)

        return enviar

    @staticmethod
    async def _no(scope: dict[str, Any], send: Any, codigo: int, motivo: str) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008, "reason": motivo})
            return
        cuerpo = json.dumps({"detail": motivo}, ensure_ascii=False).encode()
        await send({"type": "http.response.start", "status": codigo, "headers": [
            (b"content-type", b"application/json; charset=utf-8"), (b"cache-control", b"no-store"),
            (b"content-length", str(len(cuerpo)).encode())]})
        await send({"type": "http.response.body", "body": cuerpo})

    @staticmethod
    async def _pagina(scope: dict[str, Any], receive: Any, send: Any) -> None:
        from starlette.responses import HTMLResponse

        await HTMLResponse(PAGINA.read_text(encoding="utf-8"), headers={
            "Cache-Control": "no-store", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                                       "connect-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        })(scope, receive, send)


# --- rutas ------------------------------------------------------------------

def anadir_rutas(router: Any, dispositivos: Dispositivos, avisar: Callable[[str, str], Any]) -> None:
    from fastapi import HTTPException, Request
    from fastapi.responses import JSONResponse
    from pydantic import BaseModel, Field

    class Peticion(BaseModel):
        codigo: str = Field(max_length=40)
        nombre: str = Field(default="", max_length=100)

    def solo_aqui(request: Request) -> None:
        if request.scope["state"].get("dispositivo", "remoto") is not None:
            raise HTTPException(403, "Esto solo se puede hacer en el PC de JARVIS")

    def vincular(p: Peticion, request: Request) -> Any:
        if request.scope.get("state", {}).get("dispositivo", "remoto") is None:
            raise HTTPException(400, "Este PC no hace falta vincularlo")
        clave = dispositivos.vincular(p.codigo, p.nombre, request.headers.get("tailscale-user-login", ""))
        if clave is None:
            raise HTTPException(403, "Código no válido o caducado. Pide otro en el PC.")
        d = dispositivos.de_clave(clave)
        avisar("Dispositivo vinculado", f"{d.nombre if d else ''} ya puede usar JARVIS. Si no has sido tú, "
                                        "revócalo en Ajustes.")
        r = JSONResponse({"vinculado": True})
        r.set_cookie(COOKIE, clave, max_age=400 * 86400, httponly=True, samesite="lax", path="/",
                     secure=request.headers.get("x-forwarded-proto") == "https")
        return r

    def ver(request: Request) -> dict[str, Any]:
        propio = request.scope["state"]["dispositivo"]
        if propio is not None:
            return {"local": False, "este": _json(propio)}
        direccion, problema = None, ""
        try:
            direccion = publicado()
        except (ErrorRemoto, ValueError, OSError) as exc:
            problema = str(exc)
        return {"local": True, "direccion": direccion, "problema": problema,
                "dispositivos": [_json(d) for d in dispositivos.lista()]}

    def codigo(request: Request) -> dict[str, Any]:
        solo_aqui(request)
        return {"codigo": dispositivos.nuevo_codigo(), "segundos": CODIGO_S}

    def revocar(id_: str, request: Request) -> Any:
        propio = request.scope["state"]["dispositivo"]
        if propio is not None and propio.id != id_:
            raise HTTPException(403, "Desde aquí solo puedes desvincular este dispositivo")
        if not dispositivos.revocar(id_):
            raise HTTPException(404, "Ese dispositivo ya no está")
        return {"revocado": id_}

    # Con `from __future__ import annotations`, FastAPI no encuentra los tipos locales.
    vincular.__annotations__.update(p=Peticion, request=Request)
    for f in (ver, codigo, revocar):
        f.__annotations__["request"] = Request
    router.post("/vincular", response_model=None)(vincular)
    router.get("/dispositivos")(ver)
    router.post("/dispositivos/codigo")(codigo)
    router.delete("/dispositivos/{id_}")(revocar)


def _json(d: Dispositivo) -> dict[str, Any]:
    return {"id": d.id, "nombre": d.nombre, "usuario": d.usuario, "creado": d.creado, "visto": d.visto}


def abrir_dispositivos() -> Dispositivos:
    from openjarvis.core.paths import get_config_dir

    return Dispositivos(get_config_dir() / "dispositivos.db")


def con_espacio(codigo: str) -> str:
    return f"{codigo[:4]} {codigo[4:]}"


# --- consola ----------------------------------------------------------------

def main(argv: list[str]) -> None:
    orden = argv[0] if argv else "estado"
    dispositivos = abrir_dispositivos()
    try:
        print(_consola(orden, argv[1:], dispositivos))
    except ErrorRemoto as exc:
        raise SystemExit(str(exc)) from None
    finally:
        dispositivos.cerrar()


def _consola(orden: str, resto: list[str], dispositivos: Dispositivos) -> str:
    if orden == "activar":
        antes, direccion = publicado(), activar()
        lineas = [f"Abierto en la red privada: {direccion}"]
        if antes and antes != direccion:
            lineas.append("La dirección ha cambiado: en el móvil, abre la nueva. Las conversaciones que tuviera guardadas se "
                          "quedan en la vieja.")
        if not direccion.startswith("https"):
            lineas.append(SIN_HTTPS)
        return "\n".join([*lineas, "Ahora: jarvisx movil vincular"])
    if orden == "desactivar":
        return "Cerrado: ya no se llega desde fuera de este PC." if desactivar() else "Ya estaba cerrado."
    if orden == "vincular":
        direccion = publicado()
        if direccion is None:
            raise ErrorRemoto("Primero ábrelo a la red privada: jarvisx movil activar")
        return (f"En el móvil, con Tailscale conectado, abre {direccion}\n"
                f"y escribe este código (vale {CODIGO_S / 60:g} minutos): {con_espacio(dispositivos.nuevo_codigo())}")
    if orden == "revocar":
        if len(resto) != 1:
            raise ErrorRemoto("uso: jarvisx movil revocar ID")
        return "Revocado." if dispositivos.revocar(resto[0]) else "No hay ninguno con ese ID."
    if orden != "estado":
        raise ErrorRemoto("uso: jarvisx movil [activar|desactivar|vincular|revocar ID]")
    direccion = publicado()
    lineas = [f"Abierto en {direccion}" if direccion else "Cerrado: solo se usa en este PC."]
    if direccion and not direccion.startswith("https"):
        lineas.append(SIN_HTTPS)
    for d in dispositivos.lista():
        lineas.append(f"  {d.id}  {d.nombre}  {d.usuario}  último uso {dt.datetime.fromtimestamp(d.visto):%d/%m/%Y %H:%M}")
    return "\n".join(lineas)
