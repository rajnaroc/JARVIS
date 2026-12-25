"""La web de un proyecto: enseñártela y probarla.

- `Escaparates` la sirve en este PC para que la abras en el navegador. No enseña los archivos ocultos ni los de contraseñas, y la
  página no puede hablar con otros programas de este PC (Ollama, FreeLLMAPI, JARVIS…).
- `probar` la abre en un Edge invisible, con un perfil vacío y sin Internet, y cuenta qué falla. Es la herramienta con la que el
  modelo comprueba lo que hace.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import functools
import http.server
import json
import re
import tempfile
import threading
import time
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx
import websockets

from jarvis_ext.permisos import RutaNoValida
from jarvis_ext.programar import reglas
from jarvis_ext.programar.trabajo import Trabajo

LOCALES = ("127.0.0.1", "localhost", "[::1]")
# JARVIS, Ollama y FreeLLMAPI: no son del proyecto.
PUERTOS_AJENOS = frozenset({8000, 11434, 31415})
_CARPETAS = ("", "dist", "build", "out", "public", "docs", "www", "web", "src", "app")
_TIPOS = {".html": "text/html", ".htm": "text/html", ".css": "text/css", ".js": "text/javascript", ".mjs": "text/javascript",
          ".json": "application/json", ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml", ".txt": "text/plain",
          ".md": "text/plain", ".xml": "application/xml"}
# Windows puede tener cambiado el tipo de .js en el registro, y entonces el navegador no lo ejecuta.
_BINARIOS = {".wasm": "application/wasm", ".webp": "image/webp", ".avif": "image/avif", ".woff2": "font/woff2", ".woff": "font/woff",
             ".ttf": "font/ttf", ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".mp4": "video/mp4", ".ico": "image/x-icon"}


class SinWeb(RuntimeError):
    """No hay una página que abrir; el texto dice por qué."""


def portada(proyecto: Path) -> Path | None:
    """La página de entrada. En un proyecto que se compila, la compilada: la otra no funciona suelta."""
    carpetas = _CARPETAS
    try:
        tareas = json.loads((proyecto / "package.json").read_text("utf-8")).get("scripts") or {}
        if "build" in tareas:
            carpetas = ("dist", "build", "out")
    except (OSError, ValueError, AttributeError):
        pass
    for c in carpetas:
        if (f := proyecto / c / "index.html").is_file():
            return f
    sueltas = sorted(proyecto.glob("*.html")) if carpetas is _CARPETAS else []
    return sueltas[0] if sueltas else None


# ── Enseñarla ────────────────────────────────────────────────────────────────


class _Pagina(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, **_BINARIOS,
                      **{k: f"{v}; charset=utf-8" for k, v in _TIPOS.items()}}

    def __init__(self, *args: Any, proyecto: Path, raiz: Path, **k: Any) -> None:
        self.proyecto = proyecto
        super().__init__(*args, directory=str(raiz), **k)

    def send_head(self) -> Any:
        if self.headers.get("Host", "").rsplit(":", 1)[0] not in LOCALES:  # otra web que apunte su nombre a este PC
            return self.send_error(HTTPStatus.FORBIDDEN)
        try:
            pedido = Path(self.directory) / unquote(urlsplit(self.path).path).lstrip("/")
            real = reglas.ruta_real(self.proyecto, str(pedido))
        except (RutaNoValida, ValueError):
            return self.send_error(HTTPStatus.NOT_FOUND)
        if any(p.startswith(".") for p in real.relative_to(self.proyecto).parts) or reglas.es_secreto(real):
            return self.send_error(HTTPStatus.NOT_FOUND)
        return super().send_head()

    def list_directory(self, path: Any) -> None:
        self.send_error(HTTPStatus.NOT_FOUND)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        # http: queda fuera a propósito: es como se habla con los programas de este PC y de la red de casa.
        self.send_header("Content-Security-Policy", "connect-src 'self' https: wss: data: blob:; form-action 'self' https:; "
                                                    "frame-ancestors 'none'")
        super().end_headers()

    def log_message(self, *args: Any) -> None:
        pass


class _Servidor(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # en Windows dejaría abrir un puerto que ya usa otro programa


class Escaparates:
    """Un servidor pequeño por proyecto, siempre en el mismo puerto para que la web conserve lo que guarda en el navegador."""

    def __init__(self) -> None:
        self._abiertos: dict[Path, _Servidor] = {}
        self._candado = threading.Lock()

    def abrir(self, proyecto: Path, raiz: Path | None = None) -> str:
        raiz = raiz or proyecto
        with self._candado:
            if (s := self._abiertos.get(raiz)) is None:
                s = self._abiertos[raiz] = self._crear(proyecto, raiz)
                threading.Thread(target=s.serve_forever, name="escaparate", daemon=True).start()
            return f"http://127.0.0.1:{s.server_address[1]}/"

    @staticmethod
    def _crear(proyecto: Path, raiz: Path) -> _Servidor:
        manejador = functools.partial(_Pagina, proyecto=proyecto, raiz=raiz)
        primero = 18_000 + zlib.crc32(str(raiz).casefold().encode()) % 1000
        for puerto in (*range(primero, primero + 20), 0):
            with contextlib.suppress(OSError):
                return _Servidor(("127.0.0.1", puerto), manejador)
        raise SinWeb("No queda ningún puerto libre para enseñar la web")

    def direccion(self, proyecto: Path, pagina: str = "") -> str:
        """Dónde se ve una página del proyecto. Sin página, la de entrada."""
        entrada = portada(proyecto)
        if pagina:
            try:
                f = reglas.ruta_real(proyecto, pagina)
            except RutaNoValida as exc:
                raise SinWeb(f"«{pagina}» no se puede abrir: {exc}") from None
            if f.is_dir():
                f /= "index.html"
            if not f.is_file():
                raise SinWeb(f"No existe «{pagina}» en el proyecto")
        elif entrada is None:
            raise SinWeb("El proyecto no tiene una página que se abra sola (index.html)")
        else:
            f = entrada
        raiz = entrada.parent if entrada is not None and f.is_relative_to(entrada.parent) else proyecto
        relativa = f.relative_to(raiz).as_posix()
        return self.abrir(proyecto, raiz) + ("" if relativa == "index.html" else relativa)

    def cerrar(self) -> None:
        with self._candado:
            abiertos, self._abiertos = list(self._abiertos.values()), {}
        for s in abiertos:
            s.shutdown()
            s.server_close()


# ── Probarla ─────────────────────────────────────────────────────────────────


@dataclass(slots=True)
class Prueba:
    texto: str
    bien: bool
    captura: bytes = b""


@dataclass(slots=True)
class _Visto:
    errores: list[str] = field(default_factory=list)
    no_cargan: list[str] = field(default_factory=list)
    dialogos: list[str] = field(default_factory=list)


_PASOS = r"""
const visible = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
const nombres = (e) => [e.innerText, e.getAttribute('aria-label'), e.placeholder, e.title, e.name, e.type === 'submit' ? e.value : ''].filter(Boolean).map((x) => x.trim().toLowerCase());
const buscar = (donde) => {
  let e = null; try { e = document.querySelector(donde); } catch {}
  if (e) return e;
  const t = donde.trim().toLowerCase(), todos = [...document.querySelectorAll('button,a,input,select,textarea,label,summary,[role],[onclick],[tabindex],li,td,h1,h2,h3,p,span,div')].filter(visible);
  return todos.find((x) => nombres(x).includes(t)) || todos.filter((x) => nombres(x).some((n) => n.includes(t))).sort((a, b) => (a.innerText || '').length - (b.innerText || '').length)[0] || null;
};
const paso = (p) => {
  if (p.accion === 'espera') return new Promise((r) => setTimeout(() => r('hecho'), Math.min(Number(p.texto) || 500, 5000)));
  const e = buscar(String(p.donde || ''));
  if (!e) return 'NO SE ENCUENTRA';
  e.scrollIntoView({block: 'center'});
  const r = e.getBoundingClientRect(), encima = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  if (p.accion === 'ver') return '«' + (('value' in e && e.value) || e.innerText || '').trim().slice(0, 300) + '»' + (visible(e) ? '' : ' (no se ve)');
  if (!visible(e)) return 'NO SE VE en la página';
  if (e.disabled) return 'ESTÁ DESACTIVADO';
  if (p.accion === 'clic') {
    const tapado = encima && !e.contains(encima) && !encima.contains(e) ? ' (OJO: lo tapa <' + encima.tagName.toLowerCase() + (encima.id ? '#' + encima.id : '') + '>)' : '';
    e.focus?.(); e.click(); return 'hecho' + tapado;
  }
  if (p.accion === 'escribe') {
    e.focus();
    if (e.type === 'checkbox' || e.type === 'radio') { e.click(); return 'hecho'; }
    const tipo = e.tagName === 'TEXTAREA' ? HTMLTextAreaElement : e.tagName === 'SELECT' ? HTMLSelectElement : HTMLInputElement;
    if (e.isContentEditable) e.textContent = p.texto; else Object.getOwnPropertyDescriptor(tipo.prototype, 'value').set.call(e, String(p.texto ?? ''));
    for (const s of ['input', 'change']) e.dispatchEvent(new Event(s, {bubbles: true}));
    return 'hecho';
  }
};
"""
_MOVIL = r"""
(() => {
  if (!document.querySelector('meta[name=viewport]')) return 'se vería diminuta: falta <meta name="viewport" content="width=device-width, initial-scale=1">';
  const ancho = document.documentElement.clientWidth, sobra = Math.max(document.documentElement.scrollWidth, document.body?.scrollWidth || 0) - ancho;
  if (sobra <= 1) return '';
  const quien = [...document.querySelectorAll('body *')].filter((e) => e.getBoundingClientRect().right > ancho + 1 && getComputedStyle(e).position !== 'fixed')
    .filter((e, _, todos) => !todos.some((x) => x !== e && e.contains(x))).slice(0, 3)
    .map((e) => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (typeof e.className === 'string' && e.className ? '.' + e.className.trim().split(/\s+/)[0] : ''));
  return 'se sale ' + sobra + ' px por la derecha' + (quien.length ? ' por culpa de ' + quien.join(', ') : '');
})()
"""
_TECLAS = {"enter": ("Enter", 13), "escape": ("Escape", 27), "tab": ("Tab", 9), "espacio": (" ", 32), "space": (" ", 32), " ": (" ", 32),
           "arrowleft": ("ArrowLeft", 37), "izquierda": ("ArrowLeft", 37), "arrowup": ("ArrowUp", 38), "arriba": ("ArrowUp", 38),
           "arrowright": ("ArrowRight", 39), "derecha": ("ArrowRight", 39), "arrowdown": ("ArrowDown", 40), "abajo": ("ArrowDown", 40),
           "backspace": ("Backspace", 8), "delete": ("Delete", 46)}
_ACCIONES = {"clic": "clic", "click": "clic", "pulsa": "clic", "pulsar": "clic", "escribe": "escribe", "escribir": "escribe", "type": "escribe",
             "fill": "escribe", "select": "escribe", "tecla": "tecla", "key": "tecla", "press": "tecla", "ver": "ver", "mira": "ver", "read": "ver",
             "espera": "espera", "esperar": "espera", "wait": "espera",
             "recarga": "recarga", "recargar": "recarga", "reload": "recarga", "refresh": "recarga"}
MAX_PASOS, MAX_S = 25, 40.0


class _Navegador:
    """Una pestaña de Edge manejada por su protocolo de depuración."""

    def __init__(self, ws: Any, visto: _Visto) -> None:
        self._ws, self.visto, self._n = ws, visto, 0
        self._esperan: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._pedidos: dict[str, str] = {}
        self.cargada = asyncio.Event()
        self._tareas: set[asyncio.Task[Any]] = set()

    async def leer(self) -> None:
        async for texto in self._ws:
            m = json.loads(texto)
            if "id" in m:
                if (f := self._esperan.pop(m["id"], None)) and not f.done():
                    f.set_result(m.get("result") or {})
            else:
                self._suceso(m["method"], m.get("params") or {})

    async def orden(self, metodo: str, **params: Any) -> dict[str, Any]:
        self._n += 1
        f = self._esperan[self._n] = asyncio.get_running_loop().create_future()
        await self._ws.send(json.dumps({"id": self._n, "method": metodo, "params": params}))
        return await asyncio.wait_for(f, 15)

    async def js(self, codigo: str) -> Any:
        r = await self.orden("Runtime.evaluate", expression=codigo, awaitPromise=True, returnByValue=True, userGesture=True)
        return (r.get("result") or {}).get("value")

    async def recargar(self) -> bool:
        """Como F5: lo que la página haya guardado en el navegador sigue ahí."""
        self.cargada.clear()
        await self.orden("Page.reload")
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self.cargada.wait(), 12)
        await asyncio.sleep(0.3)
        return self.cargada.is_set()

    def _suceso(self, metodo: str, p: dict[str, Any]) -> None:
        v = self.visto
        if metodo == "Page.loadEventFired":
            self.cargada.set()
        elif metodo == "Runtime.exceptionThrown":
            d = p["exceptionDetails"]
            texto = (d.get("exception") or {}).get("description") or d.get("text") or "error"
            v.errores.append(f"{texto.splitlines()[0]} ({_corta(d.get('url', ''))}, línea {d.get('lineNumber', 0) + 1})")
        elif metodo == "Runtime.consoleAPICalled" and p.get("type") in ("error", "assert"):
            v.errores.append("console.error: " + " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:300])
        elif metodo == "Network.requestWillBeSent":
            self._pedidos[p["requestId"]] = p["request"]["url"]
        elif metodo == "Network.responseReceived" and p["response"]["status"] >= 400 and not p["response"]["url"].endswith("/favicon.ico"):
            v.no_cargan.append(f"{_corta(p['response']['url'])} (error {p['response']['status']:g})")
        elif metodo == "Network.loadingFailed" and not p.get("canceled"):
            url = self._pedidos.get(p["requestId"], "")
            if url and not url.endswith("/favicon.ico"):
                fuera = urlsplit(url).hostname not in ("127.0.0.1", "localhost", "::1")
                v.no_cargan.append(f"{_corta(url)}" + (" (está en Internet: aquí no hay, y sin conexión la web fallaría igual)" if fuera else ""))
        elif metodo == "Page.javascriptDialogOpening":
            v.dialogos.append(f"{p.get('type')}: «{str(p.get('message'))[:200]}»")
            t = asyncio.ensure_future(self.orden("Page.handleJavaScriptDialog", accept=True, promptText=p.get("defaultPrompt") or ""))
            self._tareas.add(t)
            t.add_done_callback(self._tareas.discard)


def _corta(url: str) -> str:
    u = urlsplit(url)
    return (unquote(u.path).lstrip("/") or "la página") if u.hostname in ("127.0.0.1", "localhost", "::1") else url[:120]


def puerto_local(url: str) -> int:
    """El puerto, si es una página servida en este PC. Que sea del proyecto lo mira encargos.py."""
    u = urlsplit(url)
    try:
        puerto = u.port or 80
    except ValueError:
        puerto = 0
    if puerto in PUERTOS_AJENOS:
        raise SinWeb(f"El puerto {puerto} es de JARVIS: pon tu servidor en otro")
    if u.scheme != "http" or u.hostname not in ("127.0.0.1", "localhost", "::1") or not puerto:
        raise SinWeb(f"Solo se prueban páginas del proyecto: un archivo («index.html») o su servidor en este PC, no «{url[:100]}»")
    return puerto


def lanzar_edge(trabajo: Trabajo, perfil: str, proxy: str, sin_proxy: str, *opciones: str) -> tuple[int, str]:
    """Un Edge invisible con ese perfil vacío, que solo sale por `proxy`. Devuelve su puerto y la dirección de su pestaña."""
    from jarvis_ext.app import buscar_edge

    trabajo.lanzar([str(buscar_edge()), "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={perfil}",
                    f"--proxy-server={proxy}", f"--proxy-bypass-list={sin_proxy}", "--disable-gpu", "--mute-audio", "--hide-scrollbars",
                    "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-sync",
                    "--disable-background-networking", "--disable-component-update", "--lang=es", "--window-size=1280,800",
                    *opciones, "about:blank"], cwd=perfil)
    aviso, limite = Path(perfil) / "DevToolsActivePort", time.monotonic() + 15
    while time.monotonic() < limite:
        with contextlib.suppress(OSError, ValueError, IndexError, httpx.HTTPError, StopIteration):
            p = int(aviso.read_text().split()[0])
            paginas = httpx.get(f"http://127.0.0.1:{p}/json", trust_env=False, timeout=3).json()
            return p, next(x["webSocketDebuggerUrl"] for x in paginas if x["type"] == "page")
        time.sleep(0.05)
    raise SinWeb("El navegador invisible no ha arrancado")


@contextlib.contextmanager
def _edge(puerto: int) -> Iterator[str]:
    """Un Edge invisible que solo llega a ese puerto. Devuelve la dirección de su pestaña."""
    trabajo = Trabajo()
    with tempfile.TemporaryDirectory(prefix="jarvis-web-", ignore_cleanup_errors=True) as perfil:
        try:
            # Todo pasa por un proxy que no existe, también lo de este PC, menos la página que se prueba.
            solo = ";".join(("<-loopback>", *(f"{h}:{puerto}" for h in LOCALES)))
            yield lanzar_edge(trabajo, perfil, "http://127.0.0.1:9", solo, "--enable-unsafe-swiftshader")[1]
        finally:
            trabajo.cerrar()


async def _hacer(n: _Navegador, paso: dict[str, Any]) -> str:
    accion, donde, texto = str(paso.get("accion") or ""), str(paso.get("donde") or ""), paso.get("texto")
    accion = _ACCIONES.get(accion.casefold(), accion)
    if accion not in _ACCIONES:
        return f"{accion}: acción desconocida; usa clic, escribe, tecla, ver, espera o recarga"
    if accion == "recarga":
        return f"recarga: {'hecho' if await n.recargar() else 'NO SE ha vuelto a cargar'}"
    if accion == "tecla":
        tecla, codigo = _TECLAS.get(str(texto or donde).casefold(), (str(texto or donde)[:1], ord((str(texto or donde) or " ")[0].upper())))
        letra = {"text": "\r" if tecla == "Enter" else tecla} if len(tecla) == 1 or tecla == "Enter" else {}
        for tipo in ("keyDown", "keyUp"):
            await n.orden("Input.dispatchKeyEvent", type=tipo, key=tecla, windowsVirtualKeyCode=codigo,
                          code=tecla if len(tecla) > 1 else "Space" if tecla == " " else f"Key{tecla.upper()}", **(letra if tipo == "keyDown" else {}))
        r = "hecho"
    else:
        r = str(await n.js(f"(() => {{ {_PASOS} return paso({json.dumps({'accion': accion, 'donde': donde, 'texto': texto})}); }})()"))
    await asyncio.sleep(0.15)
    return f"{accion}{f' «{donde}»' if donde else ''}{f' con «{texto}»' if texto not in (None, '') else ''}: {r}"


async def _probar(url: str, pasos: list[dict[str, Any]], direccion: str) -> Prueba:
    visto = _Visto()
    async with websockets.connect(direccion, max_size=None) as ws:
        n = _Navegador(ws, visto)
        lector = asyncio.ensure_future(n.leer())
        try:
            for d in ("Page", "Runtime", "Network"):
                await n.orden(f"{d}.enable")
            r = await n.orden("Page.navigate", url=url)
            if r.get("errorText"):
                raise SinWeb(f"No se puede abrir {_corta(url)}: ¿está en marcha su servidor? ({r['errorText']})")
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(n.cargada.wait(), 12)
            await asyncio.sleep(0.4)
            foto = await n.orden("Page.captureScreenshot", format="webp", quality=72)
            hechos = [f"{i}. {await _hacer(n, p)}" for i, p in enumerate(pasos[:MAX_PASOS], 1)]
            titulo, texto = await n.js("document.title"), str(await n.js("document.body?.innerText || ''"))
            await n.orden("Emulation.setDeviceMetricsOverride", width=375, height=740, deviceScaleFactor=1, mobile=True)
            await asyncio.sleep(0.3)
            movil = await n.js(_MOVIL)
        finally:
            lector.cancel()
    mal = [x for x in hechos if re.search(r": (NO SE|ESTÁ DES|acción des)|\(OJO", x)]
    bloques = [
        f"Página: {_corta(url)}, título «{titulo or 'sin título'}»",
        "Errores de JavaScript: " + _lista(visto.errores), "No se ha podido cargar: " + _lista(visto.no_cargan),
        f"En un móvil (375 px de ancho): {movil or 'cabe bien'}",
        *(["Mensajes que han saltado: " + _lista(visto.dialogos)] if visto.dialogos else []),
        *(["Pasos:\n" + "\n".join(hechos)] if hechos else []),
        "Texto que se ve" + (" al final" if hechos else "") + ":\n" + (re.sub(r"\n{2,}", "\n", texto).strip()[:1800] or "(nada: la página sale en blanco)")]
    bien = not (visto.errores or visto.no_cargan or movil or mal) and bool(texto.strip())
    return Prueba("\n".join(bloques), bien, base64.b64decode(foto.get("data") or ""))


def _lista(cosas: list[str]) -> str:
    unicas = list(dict.fromkeys(cosas))
    return "ninguno" if not unicas else "\n" + "\n".join(f"- {x}" for x in unicas[:12])


def probar(url: str, pasos: list[dict[str, Any]] | None = None) -> Prueba:
    """Abre la página y hace los pasos. Tarda un par de segundos. No llamar desde el bucle del servidor."""
    async def con_limite(direccion: str) -> Prueba:
        return await asyncio.wait_for(_probar(url, pasos or [], direccion), MAX_S)

    with _edge(puerto_local(url)) as direccion:
        try:
            return asyncio.run(con_limite(direccion))
        except (TimeoutError, websockets.WebSocketException, OSError) as exc:
            raise SinWeb(f"La página no responde: puede tener un bucle sin fin ({type(exc).__name__})") from None
