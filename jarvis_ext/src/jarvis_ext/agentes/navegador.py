"""El navegador de los agentes: un Edge invisible y vacío, sin tus sesiones ni tus contraseñas.

- Se abre la primera vez que hace falta y se cierra al acabar el trabajo. Cada ayudante tiene su pestaña.
- Solo sale a Internet (filtro.py). No descarga nada, no ve imágenes y contesta «no» a los avisos de las páginas.
- La página se lee como texto, con un número al lado de cada enlace, botón y campo: con ese número se pulsa o se escribe.
- Dice lo que es: las webs que no dejan entrar a programas no se leen, y no se intenta saltar.
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import re
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urldefrag, urlsplit

import httpx
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from jarvis_ext.agentes.documentos import texto_de_pdf
from jarvis_ext.agentes.filtro import Filtro
from jarvis_ext.programar.trabajo import Trabajo
from jarvis_ext.programar.vista import SinWeb, lanzar_edge

CARGA_S, ORDEN_S = 20.0, 15.0
MAX_PDF = 25 * 1024 * 1024
MAX_ENLACES = 40  # direcciones que se dan por cada parte
_NO_ENTRAN = re.compile(
    r"captcha|no (?:soy|eres) un robot|(?:are|not) a robot|access denied|acceso denegado|verify(?:ing)? (?:that )?you are (?:a )?human|unusual traffic"
    r"|tráfico inusual|verifica(?:ndo)? que eres (?:un )?humano|enable javascript and cookies to continue|pardon our interruption|request blocked", re.IGNORECASE)


class NoAbre(Exception):
    """No se puede leer esa página. El texto es para el modelo."""


@dataclass(slots=True)
class Pagina:
    """Una página leída. `elementos[n - 1]` es el número n."""

    url: str
    titulo: str
    texto: str
    menu: str = ""
    elementos: list[dict[str, Any]] = field(default_factory=list)
    aviso: str = ""

    def partes(self, largo: int) -> list[str]:
        return trocear(self.texto, largo)

    def contar(self, parte: int, largo: int) -> str:
        """Lo que ve el modelo: el texto de esa parte y las direcciones de sus enlaces."""
        partes = self.partes(largo)
        n = min(max(parte, 1), len(partes))
        texto = partes[n - 1]
        enlaces = [f"[#{i}] {e['url']}" for i in _numeros(texto) if (e := self.elemento(i)) and e["tipo"] == "enlace" and len(e["url"]) < 500]
        return "\n".join(x for x in (
            f"Página: {self.titulo or 'sin título'} ({self.url})" + (f", parte {n} de {len(partes)}" if len(partes) > 1 else ""), self.aviso,
            texto or "(No tiene texto.)", "Direcciones de los enlaces:\n" + "\n".join(enlaces[:MAX_ENLACES]) if enlaces else "",
            f"Menús y pie de la página: {self.menu}" if self.menu and n == 1 else "",
            f"(Sigue: abrir_web con la misma dirección y parte={n + 1})" if n < len(partes) else "") if x)

    def elemento(self, numero: int) -> dict[str, Any] | None:
        return self.elementos[numero - 1] if 0 < numero <= len(self.elementos) else None


def es_web(url: str) -> bool:
    try:
        u = urlsplit(url)
        return u.scheme in ("http", "https") and bool(u.hostname)
    except ValueError:
        return False


def trocear(texto: str, largo: int) -> list[str]:
    """En partes de ese largo, sin cortar líneas si se puede."""
    partes = []
    while len(texto) > largo:
        corte = texto.rfind("\n", largo // 2, largo)
        corte = corte if corte > 0 else largo
        partes.append(texto[:corte])
        texto = texto[corte:].lstrip("\n")
    return [*partes, texto]


def _numeros(texto: str) -> list[int]:
    return list(dict.fromkeys(int(x) for x in re.findall(r"\[#(\d{1,4})\]", texto)))


# Se ejecuta en un mundo aparte: la página no ve ni puede cambiar nada de esto.
_LEER = r"""
(() => {
  const NADA = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'SVG', 'CANVAS', 'VIDEO', 'AUDIO', 'OBJECT', 'EMBED', 'IFRAME', 'HEAD', 'PROGRESS', 'METER']);
  const BLOQUE = new Set(['ADDRESS', 'ARTICLE', 'BLOCKQUOTE', 'DD', 'DETAILS', 'DIALOG', 'DIV', 'DL', 'DT', 'FIELDSET', 'FIGCAPTION', 'FIGURE', 'FORM', 'HEADER',
    'HR', 'MAIN', 'OL', 'P', 'SECTION', 'TABLE', 'UL', 'NAV', 'FOOTER', 'ASIDE', 'SUMMARY', 'CAPTION', 'BR']);
  const MENU = 'nav, [role=navigation]', PIE = 'footer, [role=contentinfo]';
  const BOTON = 'button, summary, [role=button], [role=tab], [role=menuitem], [role=option], [role=checkbox], [role=switch], input[type=submit], input[type=button], input[type=image]';
  const BUSCA = /^(q|s|k|query|search|buscar?|busqueda|keywords?|text|term|field-keywords)$/i;
  const limpia = (t) => (t || '').replace(/\s+/g, ' ').trim();
  const elementos = [], nodos = [], texto = [], menu = [], pie = [];
  let cola = texto, linea = '', vistos = 0, letras = 0, fila = 0;
  const corta = () => { const l = limpia(linea); linea = ''; if (l && !/^[-|#\/· ]+$/.test(l) && l !== cola[cola.length - 1]) { cola.push(l); letras += l.length; } };
  const apunta = (n, d) => { nodos.push(n); elementos.push(d); return ' [#' + elementos.length + '] '; };
  const nombre = (n) => limpia(n.getAttribute('aria-label') || n.innerText || n.value || n.title || n.querySelector?.('img[alt]')?.alt || n.placeholder || '').slice(0, 160);
  const etiqueta = (n) => limpia(n.labels?.[0]?.innerText || n.getAttribute('aria-label') || n.placeholder || n.title || n.name || n.id || n.type).slice(0, 100);
  const buscador = (n) => n.type === 'search' || n.getAttribute('role') === 'searchbox' || !!n.closest('[role=search], search') || (BUSCA.test(n.name || '') && (n.form?.method || 'get') === 'get');
  const campo = (n) => {
    const tipo = (n.type || 'text').toLowerCase();
    if (tipo === 'hidden' || tipo === 'file') return;
    const d = {tipo: 'campo', clase: n.tagName === 'TEXTAREA' ? 'textarea' : tipo, nombre: etiqueta(n), busca: buscador(n), auto: n.autocomplete || ''};
    if (tipo === 'checkbox' || tipo === 'radio') { d.tipo = 'casilla'; linea += (n.checked ? ' (marcada)' : ' (sin marcar)') + apunta(n, d); return; }
    if (n.tagName === 'SELECT') { d.clase = 'elegir'; const o = [...n.options].map((x) => limpia(x.text)).filter(Boolean); linea += ' (elegir «' + d.nombre + '»: ' + o.slice(0, 20).join(' / ') + (o.length > 20 ? '…' : '') + ')' + apunta(n, d); return; }
    linea += ' (campo «' + d.nombre + '»' + (n.value && tipo !== 'password' ? ' = ' + limpia(n.value).slice(0, 80) : '') + ')' + apunta(n, d);
  };
  const cookies = (n, s) => (s.position === 'fixed' || s.position === 'sticky' || n.getAttribute('role') === 'dialog') && /cookie|consent|gdpr|onetrust|didomi|sp_message|cmp/i.test(n.id + ' ' + (typeof n.className === 'string' ? n.className : '') + ' ' + (n.getAttribute('aria-label') || ''));
  const hijos = (n) => { for (const h of (n.shadowRoot || n).childNodes) mira(h); if (n.shadowRoot) for (const h of n.childNodes) mira(h); };
  const aparte = (n, donde) => { corta(); const antes = cola; cola = donde; hijos(n); corta(); cola = antes; };
  const enlace = (n, t) => /^https?:/.test(n.href) ? apunta(n, {tipo: 'enlace', nombre: t, url: n.href}) : n.getAttribute('href')?.startsWith('javascript') || n.getAttribute('href') === '#' ? apunta(n, {tipo: 'boton', nombre: t}) : '';
  function mira(n) {
    if (++vistos > 80000 || letras > 600000) return;
    if (n.nodeType === 3) { linea += n.data.replace(/\s+/g, ' '); return; }
    if (n.nodeType !== 1 || NADA.has(n.tagName.toUpperCase())) return;
    const s = getComputedStyle(n);
    if (s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0' || s.fontSize === '0px') return;
    const E = n.tagName;
    if (cola === texto && (n.matches(MENU) || cookies(n, s))) return aparte(n, menu);
    if (cola === texto && n.matches(PIE) && !n.closest('article, main')) return aparte(n, pie);
    if (E === 'INPUT' && n.matches(BOTON)) { linea += ' (botón «' + nombre(n) + '»)' + apunta(n, {tipo: 'boton', nombre: nombre(n)}); return; }
    if (E === 'INPUT' || E === 'TEXTAREA' || E === 'SELECT') return campo(n);
    if (E === 'PRE') { corta(); for (const l of n.innerText.split('\n')) if (l.trim()) cola.push(l.trimEnd()); return; }
    const h = /^H([1-6])$/.exec(E);
    if (h || E === 'LI') { if (!fila) { corta(); linea = h ? '#'.repeat(+h[1]) + ' ' : '- '; } hijos(n); fila ? linea += ' ' : corta(); return; }
    if (E === 'TR' && !fila && !n.querySelector('table')) { corta(); fila = 1; hijos(n); fila = 0; corta(); return; }
    if (fila && (E === 'TD' || E === 'TH')) { if (linea.trim()) linea += ' | '; hijos(n); return; }
    if (E === 'A' && n.hasAttribute('href')) {
      const t = nombre(n), href = n.getAttribute('href');
      if (!t) return;
      if (n.innerText.trim()) hijos(n); else linea += t;
      if (/^(mailto|tel):/.test(href) && !linea.includes(href.slice(href.indexOf(':') + 1))) linea += ' (' + decodeURI(href.slice(href.indexOf(':') + 1).split('?')[0]) + ')';
      const marca = enlace(n, t);
      if (marca && !linea.trim() && cola.length) cola[cola.length - 1] += marca.trimEnd(); else linea += marca;
      return;
    }
    if (n.matches(BOTON) || n.isContentEditable) {
      const t = nombre(n);
      if (n.isContentEditable) { linea += ' (campo «' + (t || 'texto') + '»)' + apunta(n, {tipo: 'campo', clase: 'texto', nombre: t, busca: false, auto: ''}); return; }
      if (t) linea += ' (botón «' + t + '»)' + apunta(n, {tipo: 'boton', nombre: t});
      return;
    }
    const bloque = BLOQUE.has(E) || /^(block|flex|grid|table|list-item)/.test(s.display);
    if (bloque) fila ? linea += ' ' : corta();
    hijos(n);
    if (bloque) fila ? linea += ' ' : corta();
  }
  if (document.body) { mira(document.body); corta(); }
  globalThis.__jarvis = nodos;
  return {titulo: document.title, url: location.href, texto: texto.join('\n'), menu: [menu.join(' · ').slice(0, 1500), pie.join(' · ').slice(0, 1200)].filter(Boolean).join(' · '), elementos};
})()
"""
_PULSAR = "(() => { const e = globalThis.__jarvis?.[%d]; if (!e?.isConnected) return false; e.scrollIntoView({block: 'center'}); e.focus?.(); e.click(); return true; })()"
_ESCRIBIR = r"""
((n, texto) => {
  const e = globalThis.__jarvis?.[n];
  if (!e?.isConnected) return 'ya no está';
  e.scrollIntoView({block: 'center'}); e.focus();
  if (e.tagName === 'SELECT') {
    const o = [...e.options].find((x) => x.text.trim().toLowerCase() === texto.trim().toLowerCase()) || [...e.options].find((x) => x.text.toLowerCase().includes(texto.trim().toLowerCase()));
    if (!o) return 'no tiene esa opción'; e.value = o.value;
  } else if (e.isContentEditable) e.textContent = texto;
  else Object.getOwnPropertyDescriptor(e.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype, 'value').set.call(e, texto);
  for (const s of ['input', 'change']) e.dispatchEvent(new Event(s, {bubbles: true}));
  return '';
})(%d, %s)
"""


class Pestana:
    """Una página abierta. Hace una cosa cada vez; no llamar desde el bucle del servidor."""

    def __init__(self, direccion: str, proxy: str, comprobar: Callable[[], None] = lambda: None) -> None:
        """`comprobar` se llama a menudo mientras se espera: lanza si hay que dejarlo."""
        self._ws = connect(direccion, max_size=None, proxy=None, compression=None, open_timeout=10)
        self._proxy, self._comprobar, self._turno, self._n = proxy, comprobar, threading.RLock(), 0
        self._cargada, self._cambios, self._mundo = False, 0, 0
        self._respuesta: dict[str, Any] = {}
        self.pagina: Pagina | None = None
        self.escrito: dict[str, str] = {}  # lo que se ha escrito en la página y aún no se ha enviado
        for d in ("Page", "Network"):
            self._orden(f"{d}.enable")
        self._marco = self._orden("Page.getFrameTree")["frameTree"]["frame"]["id"]
        self._orden("Browser.setDownloadBehavior", behavior="deny")

    # ── Lo que se puede hacer ──

    def abrir(self, url: str) -> Pagina:
        if not es_web(url):  # file:, data:, edge:… no pasan por el filtro
            raise NoAbre("Solo se pueden abrir direcciones de Internet, que empiezan por http:// o https://.")
        with self._turno:
            if self.pagina and urldefrag(url)[0] == urldefrag(self.pagina.url)[0] and not self.escrito:
                return self.pagina
            self._empezar()
            r = self._orden("Page.navigate", url=url)
            error = str(r.get("errorText") or "")
            if error and not (error == "net::ERR_ABORTED" and self._es_pdf()):
                raise NoAbre(_explicar(url, error))
            self._hasta_cargada()
            if self._es_pdf():
                self.pagina = Pagina(url, urlsplit(url).path.rsplit("/", 1)[-1], self._pdf(url))
                return self.pagina
            return self._leer()

    def pulsar(self, numero: int) -> tuple[Pagina, str]:
        """La página como queda y, si es la misma, lo que hay de nuevo en ella."""
        with self._turno:
            e = self._elemento(numero)
            if e["tipo"] == "enlace":
                return self.abrir(e["url"]), ""
            visto = self._y_ver(lambda: self._clic(numero))
            self.escrito = {} if e["tipo"] == "boton" else self.escrito
            return visto

    def escribir(self, campos: list[tuple[int, str]], pulsar: int = 0) -> tuple[Pagina, str]:
        """Rellena esos campos y, al acabar, pulsa ese botón. Sin botón y con un solo campo de texto, la tecla Intro."""
        with self._turno:
            for n, _ in campos:
                if (e := self._elemento(n))["tipo"] != "campo":
                    raise NoAbre(f"El {n} no es un campo: es «{e['nombre']}». Púlsalo con pulsar_web.")
            if pulsar:
                self._elemento(pulsar)
            intro = not pulsar and len(campos) == 1 and self._elemento(campos[0][0])["clase"] not in ("elegir", "textarea")

            def hacer() -> None:
                for n, texto in campos:
                    nombre = self._elemento(n)["nombre"]
                    if mal := self._js(_ESCRIBIR % (n - 1, json.dumps(texto))):
                        raise NoAbre(f"No se ha escrito en «{nombre}»: {mal}.")
                    self.escrito[nombre] = texto
                if pulsar:
                    self._clic(pulsar)
                for tipo in ("keyDown", "keyUp") if intro else ():
                    self._orden("Input.dispatchKeyEvent", type=tipo, key="Enter", code="Enter", windowsVirtualKeyCode=13,
                                **({"text": "\r"} if tipo == "keyDown" else {}))

            visto = self._y_ver(hacer)
            self.escrito = {} if pulsar or intro else self.escrito
            return visto

    def imprimir(self, html: str) -> bytes:
        """Un documento de JARVIS en PDF: A4, con el número de página."""
        with self._turno:
            self._orden("Emulation.setScriptExecutionDisabled", value=True)
            self._orden("Page.setDocumentContent", frameId=self._marco, html=html)
            pie = '<div style="font-size:8px;width:100%;text-align:center;color:#667"><span class="pageNumber"></span> / <span class="totalPages"></span></div>'
            r = self._orden("Page.printToPDF", segundos=60, printBackground=True, preferCSSPageSize=True, displayHeaderFooter=True,
                            headerTemplate="<span></span>", footerTemplate=pie)
            if not r.get("data"):
                raise NoAbre("No se ha podido hacer el PDF. Prueba a guardarlo como .docx.")
            return base64.b64decode(r["data"])

    def cerrar(self) -> None:
        with contextlib.suppress(Exception):
            self._ws.close()

    # ── Por dentro ──

    def _elemento(self, numero: int) -> dict[str, Any]:
        if self.pagina is None:
            raise NoAbre("No hay ninguna página abierta. Usa antes abrir_web.")
        e = self.pagina.elemento(numero)
        if e is None:
            raise NoAbre(f"En la página abierta no hay ningún número {numero}.")
        return e

    def _clic(self, numero: int) -> None:
        if not self._js(_PULSAR % (numero - 1)):
            raise NoAbre(f"El {numero} ya no está en la página: ha cambiado. Vuelve a abrirla para ver los números de ahora.")

    def _y_ver(self, hacer: Callable[[], Any]) -> tuple[Pagina, str]:
        antes, cambios = self.pagina, self._cambios
        assert antes is not None
        self._empezar(cargada=True)
        hacer()
        self._esperar(lambda: self._cambios > cambios, 1.2)  # ¿se va a otra página?
        if self._cambios > cambios:
            self._hasta_cargada()
        nueva = self._leer()
        if urldefrag(nueva.url)[0] != urldefrag(antes.url)[0]:
            return nueva, ""
        ya = set(antes.texto.split("\n"))
        return nueva, "\n".join(x for x in nueva.texto.split("\n") if x not in ya) or "(No ha cambiado nada en la página.)"

    def _empezar(self, cargada: bool = False) -> None:
        self._cargada = cargada
        if not cargada:
            self._respuesta, self.pagina = {}, None

    def _es_pdf(self) -> bool:
        return self._respuesta.get("mimeType") == "application/pdf"

    def _hasta_cargada(self) -> None:
        self._esperar(lambda: self._cargada or self._es_pdf(), CARGA_S)  # si tarda más, se lee lo que haya

    def _leer(self) -> Pagina:
        largo, cambios = -1, self._cambios
        for i in range(8):  # muchas páginas siguen rellenándose después de cargar
            if self._cambios != cambios:  # y otras se van solas a otra dirección
                cambios = self._cambios
                self._hasta_cargada()
            ahora = int(self._js("(document.body?.innerText || '').length") or 0)
            if ahora == largo and (ahora > 200 or i > 4):
                break
            largo = ahora
            if i == 1:
                self._js("scrollTo(0, document.documentElement.scrollHeight)")
            self._esperar(lambda: False, 0.35)
        d = self._js(_LEER)
        if not isinstance(d, dict) or not es_web(d["url"]):
            self.pagina = None
            raise NoAbre("La página no se deja leer. Prueba con otra.")
        estado = int(self._respuesta.get("status") or 200)
        aviso = f"(La web ha contestado con el error {estado}.)" if estado >= 400 else ""
        if len(d["texto"]) < 1500 and (_NO_ENTRAN.search(f"{d['titulo']}\n{d['texto']}") or (estado in (401, 403, 429, 503) and len(d["texto"]) < 400)):
            self.pagina = None
            raise NoAbre(f"{urlsplit(d['url']).hostname} no deja entrar a programas. No insistas ni intentes saltártelo: busca el dato en otra web.")
        if self.pagina is None or urldefrag(d["url"])[0] != urldefrag(self.pagina.url)[0]:
            self.escrito = {}
        self.pagina = Pagina(aviso=aviso, **d)
        return self.pagina

    def _pdf(self, url: str) -> str:
        """Por el mismo filtro. No queda ningún archivo."""
        datos = bytearray()
        try:
            with httpx.Client(proxy=self._proxy, trust_env=False, timeout=30, follow_redirects=True) as c, c.stream("GET", url) as r:
                r.raise_for_status()
                for t in r.iter_bytes():
                    datos += t
                    if len(datos) > MAX_PDF:
                        raise NoAbre("Ese PDF pesa demasiado para leerlo.")
            return texto_de_pdf(io.BytesIO(bytes(datos))) or "(Este PDF no tiene texto: será un escaneado.)"
        except NoAbre:
            raise
        except Exception as exc:  # noqa: BLE001 - un PDF roto falla de muchas formas
            raise NoAbre(f"No se ha podido leer ese PDF ({type(exc).__name__}).") from None

    # ── Protocolo ──

    def _js(self, codigo: str) -> Any:
        for _ in range(2):
            if not self._mundo:
                self._mundo = self._orden("Page.createIsolatedWorld", frameId=self._marco, worldName="jarvis").get("executionContextId", 0)
            r = self._orden("Runtime.evaluate", expression=codigo, contextId=self._mundo, returnByValue=True)
            if "error" not in r:
                return (r.get("result") or {}).get("value")
            self._mundo = 0  # la página ha cambiado sola
        return None

    def _orden(self, metodo: str, segundos: float = ORDEN_S, **params: Any) -> dict[str, Any]:
        with self._turno:
            n, limite = self._mandar(metodo, **params), time.monotonic() + segundos
            while (m := self._recibir(limite - time.monotonic())) is not None:
                if m.get("id") == n:
                    return {"error": m["error"]} if "error" in m else m.get("result") or {}
            raise NoAbre("La página se ha quedado colgada. Prueba con otra.")

    def _mandar(self, metodo: str, **params: Any) -> int:
        self._n += 1
        try:
            self._ws.send(json.dumps({"id": self._n, "method": metodo, "params": params}))
        except (WebSocketException, OSError):
            raise NoAbre("El navegador se ha cerrado.") from None
        return self._n

    def _recibir(self, segundos: float) -> dict[str, Any] | None:
        limite = time.monotonic() + segundos
        while (queda := limite - time.monotonic()) > 0:
            self._comprobar()
            try:
                m = json.loads(self._ws.recv(timeout=min(queda, 0.5)))
                break
            except TimeoutError:
                continue
            except (WebSocketException, OSError):
                raise NoAbre("El navegador se ha cerrado.") from None
        else:
            return None
        if "id" not in m:
            self._suceso(m["method"], m.get("params") or {})
        return m

    def _esperar(self, lista: Callable[[], bool], segundos: float) -> None:
        limite = time.monotonic() + segundos
        while not lista() and self._recibir(limite - time.monotonic()) is not None:
            pass

    def _suceso(self, metodo: str, p: dict[str, Any]) -> None:
        if metodo == "Page.loadEventFired":
            self._cargada = True
        elif metodo == "Page.frameStartedLoading" and p.get("frameId") == self._marco:
            self._cambios, self._cargada = self._cambios + 1, False
        elif metodo == "Page.frameNavigated" and p["frame"]["id"] == self._marco:
            self._mundo = 0
        elif metodo == "Network.responseReceived" and p.get("type") == "Document" and p.get("frameId") == self._marco:
            self._respuesta = p["response"]
        elif metodo == "Page.javascriptDialogOpening":
            self._mandar("Page.handleJavaScriptDialog", accept=p.get("type") == "beforeunload")


class Navegador:
    """Un Edge por trabajo. Se abre solo la primera vez que alguien pide una pestaña."""

    def __init__(self, crear_filtro: Callable[[], Filtro] = Filtro, comprobar: Callable[[], None] = lambda: None) -> None:
        self._crear_filtro, self._comprobar, self._candado = crear_filtro, comprobar, threading.Lock()
        self._trabajo: Trabajo | None = None
        self._perfil: tempfile.TemporaryDirectory[str] | None = None
        self._filtro: Filtro | None = None
        self._puerto, self._cerrado = 0, False

    def pestana(self) -> Pestana:
        with self._candado:
            if self._cerrado:
                raise NoAbre("El navegador ya está cerrado.")
            try:
                if self._trabajo is None:
                    self._trabajo, self._filtro = Trabajo(), self._crear_filtro()
                    self._perfil = tempfile.TemporaryDirectory(prefix="jarvis-agente-", ignore_cleanup_errors=True)
                    # «<-loopback>»: también lo de este PC pasa por el filtro, que no lo deja salir.
                    self._puerto, direccion = lanzar_edge(self._trabajo, self._perfil.name, self._filtro.direccion, "<-loopback>", "--disable-quic",
                                                          "--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--blink-settings=imagesEnabled=false")
                else:
                    direccion = httpx.put(f"http://127.0.0.1:{self._puerto}/json/new?about:blank", trust_env=False, timeout=10).json()["webSocketDebuggerUrl"]
                assert self._filtro is not None
                return Pestana(direccion, self._filtro.direccion, self._comprobar)
            except (SinWeb, OSError, httpx.HTTPError, WebSocketException, ValueError, KeyError) as exc:
                raise NoAbre(f"No se ha podido abrir el navegador ({type(exc).__name__}).") from exc

    def pdf(self, html: str) -> bytes:
        p = self.pestana()
        try:
            return p.imprimir(html)
        finally:
            p.cerrar()

    def cerrar(self) -> None:
        with self._candado:
            self._cerrado = True
            for x in (self._trabajo, self._filtro):
                if x is not None:
                    x.cerrar()
            if self._perfil is not None:
                self._perfil.cleanup()
            self._trabajo = self._filtro = self._perfil = None


def _explicar(url: str, error: str) -> str:
    donde = urlsplit(url).hostname or url[:80]
    if "NAME_NOT_RESOLVED" in error or "TUNNEL_CONNECTION_FAILED" in error:
        return f"{donde} no existe, no contesta o no está en Internet. Comprueba la dirección o búscala con web_search."
    if "CERT" in error or "SSL" in error:
        return f"{donde} no es segura (certificado malo). Prueba con otra."
    return f"No se puede abrir {donde} ({error.removeprefix('net::')}). Prueba con otra."
