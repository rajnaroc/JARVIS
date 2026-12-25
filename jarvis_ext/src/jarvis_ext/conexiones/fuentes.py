"""De dónde lee JARVIS lo que le conectas: tus carpetas, las noticias, GitHub y Notion.

Cada una es un conector de OpenJarvis (BaseConnector): lo pone al día su SyncEngine y se busca en su almacén. De los suyos se usan
las peticiones. Lo que se corrige aquí fallaba siempre, o a partir de la segunda vez:

- Carpetas: al reiniciar se olvidaba de cuál era, no leía Word ni PDF y seguía encontrando lo que ya habías borrado.
- Noticias: comparaba fechas con y sin zona horaria (error desde la segunda vez) y cogía 5 de cada medio.
- GitHub: mandaba la fecha mal escrita (error desde la segunda vez) y los avisos ya leídos no se iban nunca.
- Notion: solo los 100 primeros párrafos de cada página, sin columnas ni tablas; y si Notion pedía ir más despacio, volvía a empezar.
"""

from __future__ import annotations

import datetime as dt
import functools
import hashlib
import html
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from openjarvis.connectors import github_notifications, news_rss, notion
from openjarvis.connectors._stubs import BaseConnector, Document, SyncStatus

from jarvis_ext.tiempo import sombra

log = logging.getLogger("jarvis_ext.conexiones")

ESPERA_S = 20


class ErrorConexion(RuntimeError):
    """Fallo con un texto que se le puede enseñar al usuario. Nunca lleva una clave."""


class Fuente(BaseConnector):
    auth_type = "local"
    caduca_dias = 0  # lo más viejo se borra. 0: nunca

    def __init__(self) -> None:
        self.vigentes: set[str] | None = None  # si se ha visto todo lo que hay: lo guardado que no esté aquí ya no existe
        self.leidos: dict[str, tuple[str, str]] = {}  # título y fecha de cada uno
        self.aviso = ""  # ha ido bien, pero no del todo

    def leer(self, desde: dt.datetime | None) -> Iterator[Document]:
        raise NotImplementedError

    def sync(self, *, since: dt.datetime | None = None, cursor: str | None = None) -> Iterator[Document]:  # noqa: ARG002
        """Lo que falle llega a la página tal cual: siempre en español y sin datos."""
        try:
            for d in self.leer(since):
                if not d.metadata.get("sin_fecha"):
                    self.leidos[d.doc_id] = d.title, d.timestamp.isoformat()
                yield d
        except ErrorConexion:
            raise
        except httpx.HTTPStatusError as exc:
            raise ErrorConexion(self.por_que(exc.response.status_code)) from None
        except httpx.HTTPError:
            raise ErrorConexion(f"No se ha podido hablar con {self.display_name}. Comprueba la conexión a Internet") from None
        except Exception as exc:
            log.exception("fallo al leer %s", self.connector_id)
            raise ErrorConexion(f"Ha fallado al leer ({type(exc).__name__}). El detalle está en el registro de JARVIS") from exc

    def por_que(self, codigo: int) -> str:
        if codigo == 401:
            return f"{self.display_name} ya no acepta la clave: habrá caducado o la has borrado. Pon una nueva"
        if codigo == 429:
            return f"{self.display_name} pide ir más despacio. Se vuelve a intentar dentro de un rato"
        return f"{self.display_name} ha contestado con el error {codigo}"

    def is_connected(self) -> bool:
        return True

    def disconnect(self) -> None:
        """Quitar una conexión es cosa del servicio: ajustes, clave y lo guardado."""

    def sync_status(self) -> SyncStatus:
        return SyncStatus()


# ── Tus carpetas ──

EXTENSIONES = frozenset({".md", ".txt", ".pdf", ".docx", ".xlsx", ".csv", ".html", ".htm"})
NO_ENTRAR = frozenset({"node_modules", "__pycache__", "venv", "env", "site-packages", "dist", "build", "target", "vendor"})
MAX_DOCUMENTOS = 2000
MAX_PAGINAS = 60  # de cada PDF: sacar el texto es lento
MAX_PESO = 30 * 1024 * 1024


class Documentos(Fuente):
    connector_id, display_name = "documentos", "Tus documentos"

    def __init__(self, carpetas: list[Path], guardados: dict[str, str], vistos: dict[str, float]) -> None:
        """`guardados`: de cuándo es la copia de cada uno. `vistos`: los ya leídos desde que se abrió JARVIS, también los que no tienen texto."""
        super().__init__()
        self.carpetas, self.guardados, self.vistos = carpetas, guardados, vistos

    def leer(self, desde: dt.datetime | None) -> Iterator[Document]:  # noqa: ARG002 - un archivo viejo puede acabar de llegar
        from jarvis_ext.agentes import documentos
        from jarvis_ext.herramientas._base import ErrorHerramienta

        faltan = [c for c in self.carpetas if not c.is_dir()]
        todos = sorted(archivos([c for c in self.carpetas if c not in faltan]), key=lambda x: -x[1])
        elegidos = {f"{self.connector_id}:{ruta}": (ruta, momento) for ruta, momento in todos[:MAX_DOCUMENTOS]}
        if faltan:  # un disco sin enchufar no es haberlo borrado todo
            self.aviso = "No encuentro " + ", ".join(str(c) for c in faltan)
        else:
            self.vigentes = set(elegidos)
        if len(todos) > MAX_DOCUMENTOS:
            self.aviso = f"Hay {len(todos)} documentos: se usan los {MAX_DOCUMENTOS} más recientes"
        for id_, (ruta, momento) in elegidos.items():
            cuando = dt.datetime.fromtimestamp(momento, dt.UTC)
            if self.vistos.get(id_) == momento or self.guardados.get(id_) == cuando.isoformat():
                continue
            self.vistos[id_] = momento
            try:
                texto = documentos.leer(ruta, paginas=MAX_PAGINAS)
            except ErrorHerramienta:  # escaneado, con contraseña o abierto en otro programa
                continue
            yield Document(doc_id=id_, source=self.connector_id, doc_type="document", content=texto, title=ruta.name, timestamp=cuando,
                           url=str(ruta))


def archivos(carpetas: list[Path]) -> Iterator[tuple[Path, float]]:
    """Los documentos que hay dentro y de cuándo son. No sigue enlaces ni entra en lo oculto, en lo de los programas ni en lo que parece secreto."""
    from openjarvis.security import file_policy

    pila = list(carpetas)
    while pila:
        try:
            with os.scandir(pila.pop()) as entradas:
                for e in entradas:
                    if e.name.startswith((".", "$", "~$")):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        if not e.is_junction() and e.name.casefold() not in NO_ENTRAR:
                            pila.append(Path(e.path))
                    elif e.is_file(follow_symlinks=False) and os.path.splitext(e.name)[1].casefold() in EXTENSIONES:
                        st = e.stat()
                        if st.st_size <= MAX_PESO and not file_policy.is_sensitive_file(Path(e.path)):
                            yield Path(e.path), st.st_mtime
        except OSError:  # sin permiso, o borrada mientras se miraba
            continue


# ── Noticias ──

# Comprobados el 25-dic-2026. Vale cualquier otro: se busca solo con la dirección de la web.
MEDIOS = {
    "BBC Mundo": "https://feeds.bbci.co.uk/mundo/rss.xml",
    "El País": "https://feeds.elpais.com/mrss-s/pages/ep/site/elpais.com/portada",
    "elDiario.es": "https://www.eldiario.es/rss/",
    "20minutos": "https://www.20minutos.es/rss/",
    "El Confidencial": "https://rss.elconfidencial.com/espana/",
    "Marca": "https://e00-marca.uecdn.es/rss/portada.xml",
    "AS": "https://feeds.as.com/mrss-s/pages/as/site/as.com/portada",
    "Xataka": "https://www.xataka.com/feedburner.xml",
    "3DJuegos": "https://www.3djuegos.com/feedburner.xml",
    "Vida Extra": "https://www.vidaextra.com/feedburner.xml",
    "Hacker News": "https://news.ycombinator.com/rss",
}
MAX_DE_CADA_MEDIO = 40
MAX_RESUMEN = 400


class Noticias(Fuente):
    connector_id, display_name = "noticias", "Las noticias"
    caduca_dias = 30

    def __init__(self, medios: list[dict[str, str]]) -> None:
        super().__init__()
        self.medios = medios

    def leer(self, desde: dt.datetime | None) -> Iterator[Document]:  # noqa: ARG002 - lo ya guardado lo descarta el almacén
        fallan = []
        for m in self.medios:
            try:
                nuevas = list(titulares(news_rss._fetch_feed(m["url"])))[:MAX_DE_CADA_MEDIO]  # noqa: SLF001
            except (httpx.HTTPError, ValueError, ET.ParseError) as exc:
                log.info("no se puede leer %s: %s", m["url"], exc)
                fallan.append(m["nombre"])
                continue
            for titulo, resumen, enlace, cuando in nuevas:
                yield Document(doc_id=f"{self.connector_id}:{hashlib.sha256((enlace or titulo).encode()).hexdigest()[:16]}", source=self.connector_id,
                               doc_type="article", content=resumen or titulo, title=titulo, author=m["nombre"], url=enlace,
                               timestamp=cuando or dt.datetime.now(dt.UTC), metadata={} if cuando else {"sin_fecha": True})
        if fallan and len(fallan) == len(self.medios):
            raise ErrorConexion("No se ha podido leer ningún medio. Comprueba la conexión a Internet")
        if fallan:
            self.aviso = f"No se ha podido leer {', '.join(fallan)}"


def medio(direccion: str) -> dict[str, str]:
    """El canal de noticias de una web, con su nombre. Vale la dirección de la web a secas: la portada suele decir cuál es su canal."""
    url = direccion.strip()
    url = url if "://" in url else f"https://{url}"
    if urlsplit(url).path in ("", "/"):
        for nombre, conocido in MEDIOS.items():
            if _dominio(conocido) == _dominio(url):
                return {"nombre": nombre, "url": conocido}
    texto = _bajar(url)
    canal = _canal(texto)
    if canal is None:
        enlace = next((html.unescape(m[2]) for e in re.findall(r"<link\b[^>]*>", texto, re.IGNORECASE)
                       if re.search(r"application/(?:rss|atom)\+xml", e, re.IGNORECASE)
                       and (m := re.search(r"""\bhref\s*=\s*(["'])(.+?)\1""", e, re.IGNORECASE))), None)
        for sitio in (enlace,) if enlace else ("/feed", "/rss", "/rss.xml", "/feed.xml", "/index.xml"):  # donde suele estar
            try:
                canal = _canal(_bajar(urljoin(url, sitio)))
            except ErrorConexion:
                continue
            if canal is not None:
                url = urljoin(url, sitio)
                break
        else:
            raise ErrorConexion("No encuentro el canal de noticias (RSS) de esa web. Si sabes su dirección, pega esa; si no, prueba con otra")
    titulo = texto_plano(next((e.text for e in canal.iter() if _etiqueta(e) == "title" and e.text), ""))
    nombre = re.split(r"\s+[-–—|·:]\s+", titulo)[0]  # «El Diario - Noticias de última hora»
    if sombra(nombre) in ("", "portada", "noticias", "ultimas noticias", "inicio", "home", "rss", "rss feed"):
        nombre = (urlsplit(url).hostname or url).removeprefix("www.")
    return {"nombre": nombre[:60], "url": url}


def _dominio(url: str) -> str:
    return ".".join((urlsplit(url).hostname or "").split(".")[-2:])


def _bajar(url: str) -> str:
    try:
        return news_rss._fetch_feed(url)  # noqa: SLF001 - comprueba que cada dirección sea pública, también tras una redirección
    except httpx.HTTPStatusError as exc:
        raise ErrorConexion(f"Esa web ha contestado con el error {exc.response.status_code}") from None
    except httpx.HTTPError:
        raise ErrorConexion("No se ha podido abrir esa dirección") from None
    except ValueError:
        raise ErrorConexion("Esa dirección no existe o no es de una web pública") from None


def _canal(texto: str) -> ET.Element | None:
    try:
        raiz = ET.fromstring(texto)
    except ET.ParseError:
        return None
    return raiz if _etiqueta(raiz) in ("rss", "feed", "RDF") else None


def _etiqueta(e: ET.Element) -> str:
    return str(e.tag).rsplit("}", 1)[-1]


def titulares(xml: str) -> Iterator[tuple[str, str, str, dt.datetime | None]]:
    """(título, resumen, enlace, cuándo) de un canal RSS o Atom."""
    ahora = dt.datetime.now(dt.UTC)
    for e in ET.fromstring(xml).iter():
        if _etiqueta(e) not in ("item", "entry"):
            continue
        d: dict[str, str] = {}
        for h in e:
            if "mrss" in str(h.tag) or (_etiqueta(h) == "link" and h.get("rel", "alternate") != "alternate"):
                continue  # el título de la foto, no el de la noticia; o un enlace a otra cosa
            d.setdefault(_etiqueta(h), (h.text or h.get("href") or "").strip())
        titulo = texto_plano(d.get("title", ""))
        if not titulo:
            continue
        resumen = texto_plano(d.get("description") or d.get("summary") or d.get("encoded") or d.get("content") or "")
        resumen = resumen if len(resumen) > 15 else ""  # Hacker News pone «Comments» en todas
        enlace = d.get("link", "")
        cuando = _fecha(d.get("pubDate") or d.get("published") or d.get("updated") or d.get("date") or "")
        yield (titulo[:300], resumen if len(resumen) <= MAX_RESUMEN else resumen[:MAX_RESUMEN].rsplit(" ", 1)[0] + "…",
               enlace if enlace.startswith(("https://", "http://")) else "", cuando and min(cuando, ahora))


def texto_plano(t: str) -> str:
    """Sin etiquetas. Muchos medios escriben el HTML dos veces codificado."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*(?:>|$)", " ", html.unescape(t)))).strip()


def _fecha(t: str) -> dt.datetime | None:
    for leer in (parsedate_to_datetime, dt.datetime.fromisoformat):
        try:
            d = leer(t.strip())
        except (ValueError, TypeError, IndexError):
            continue
        return (d if d.tzinfo else d.replace(tzinfo=dt.UTC)).astimezone(dt.UTC)
    return None


# ── GitHub ──

GITHUB = "https://api.github.com"
PERMISO_GITHUB = "notifications"
MOTIVOS = {
    "assign": "te lo han asignado", "author": "lo abriste tú", "comment": "has comentado ahí", "ci_activity": "han acabado las comprobaciones",
    "invitation": "te han invitado", "manual": "lo sigues", "mention": "te mencionan", "team_mention": "mencionan a tu equipo",
    "review_requested": "piden que lo revises", "approval_requested": "piden que lo apruebes", "security_alert": "hay un fallo de seguridad",
    "state_change": "cambiaste su estado", "subscribed": "sigues el repositorio",
}
TIPOS = {
    "Issue": "Incidencia", "PullRequest": "Propuesta de cambios", "Release": "Versión nueva", "Commit": "Commit", "Discussion": "Debate",
    "CheckSuite": "Comprobaciones", "RepositoryInvitation": "Invitación", "RepositoryVulnerabilityAlert": "Aviso de seguridad",
}


class GitHub(Fuente):
    """Los avisos sin leer: lo que saldría en la campana de github.com."""

    connector_id, display_name = "github", "GitHub"

    def __init__(self, clave: str) -> None:
        super().__init__()
        self._clave = clave

    def leer(self, desde: dt.datetime | None) -> Iterator[Document]:  # noqa: ARG002 - siempre todos: los que falten es que ya los has leído
        avisos = github_notifications._github_api_get(self._clave, {"per_page": "50"})  # noqa: SLF001
        self.vigentes = {f"{self.connector_id}:{a['id']}" for a in avisos}
        for a in avisos:
            tema, repo = a.get("subject") or {}, a.get("repository") or {}
            que = TIPOS.get(tema.get("type", ""), tema.get("type") or "Aviso")
            motivo = MOTIVOS.get(a.get("reason", ""), a.get("reason") or "")
            yield Document(doc_id=f"{self.connector_id}:{a['id']}", source=self.connector_id, doc_type="notification",
                           content=f"{que} en {repo.get('full_name', '?')}" + (f": {motivo}" if motivo else ""), title=tema.get("title") or que,
                           author=repo.get("full_name", ""), timestamp=_fecha(a.get("updated_at") or "") or dt.datetime.now(dt.UTC),
                           url=_en_la_web(tema.get("url") or "", repo.get("html_url") or ""))

    def por_que(self, codigo: int) -> str:
        if codigo in (403, 404):
            return f"GitHub no deja leer tus avisos con esa clave. Tiene que llevar el permiso «{PERMISO_GITHUB}»"
        return super().por_que(codigo)


def _en_la_web(api: str, repo: str) -> str:
    """GitHub da la dirección para programas; esta es la que se abre en el navegador."""
    m = re.fullmatch(r"https://api\.github\.com/repos/([\w.-]+/[\w.-]+)/(issues|pulls|commits)/(\w+)", api)
    if m:
        return f"https://github.com/{m[1]}/{ {'issues': 'issues', 'pulls': 'pull', 'commits': 'commit'}[m[2]] }/{m[3]}"
    return f"{repo}/releases" if repo and "/releases/" in api else repo


def entrar_en_github(clave: str) -> str:
    """Comprueba la clave y devuelve de quién es. Solo vale una que no pueda hacer nada más que leer avisos."""
    if clave.startswith("github_pat_"):
        raise ErrorConexion("GitHub no deja leer los avisos con las claves nuevas (github_pat_…). Tiene que ser de las «classic», que empiezan por ghp_")
    r = _preguntar("GitHub", f"{GITHUB}/user", {"Authorization": f"Bearer {clave}", "Accept": "application/vnd.github+json"})
    permisos = {p.strip() for p in r.headers.get("x-oauth-scopes", "").split(",") if p.strip()}
    if PERMISO_GITHUB not in permisos:
        raise ErrorConexion(f"Con esa clave no se pueden leer tus avisos. Crea otra y marca «{PERMISO_GITHUB}»")
    if sobran := sorted(permisos - {PERMISO_GITHUB}):
        raise ErrorConexion(f"Esa clave puede hacer más que leer avisos ({', '.join(sobran)}). Crea una que solo tenga «{PERMISO_GITHUB}»")
    return str(r.json().get("login") or "?")


# ── Notion ──

MAX_BLOQUES = 1500  # de cada página
MARGEN_NOTION = dt.timedelta(minutes=2)  # Notion solo dice el minuto en que cambió


class Notion(Fuente):
    connector_id, display_name = "notion", "Notion"

    def __init__(self, clave: str) -> None:
        super().__init__()
        self._clave = clave

    def leer(self, desde: dt.datetime | None) -> Iterator[Document]:
        con_paciencia()
        ids, cursor = set(), None
        while True:
            r = notion._notion_api_search(self._clave, cursor=cursor)  # noqa: SLF001
            ids |= {f"{self.connector_id}:{x['id']}" for x in r.get("results", []) if not (x.get("archived") or x.get("in_trash"))}
            cursor = r.get("next_cursor") if r.get("has_more") else None
            if not cursor:
                break
        self.vigentes = ids
        if not ids:
            self.aviso = "Todavía no le has dado acceso a ninguna página: en Notion, abre una y añádele la conexión"
            return
        for d in notion.NotionConnector(token=self._clave).sync(since=desde - MARGEN_NOTION if desde else None):
            if d.doc_id in ids:
                d.title = d.title if d.title.strip("()") not in ("", "Untitled") else "(sin título)"
                d.content = d.content or d.title  # sin texto no se guardaría
                yield d


def entrar_en_notion(clave: str) -> str:
    r = _preguntar("Notion", f"{notion._NOTION_API_BASE}/users/me", notion._notion_headers(clave))  # noqa: SLF001
    d = r.json()
    return str((d.get("bot") or {}).get("workspace_name") or d.get("name") or "tu espacio")


def con_paciencia() -> None:
    """Pone en el conector de Notion la página entera y la espera que pide cuando va demasiado deprisa. Idempotente."""
    if getattr(notion, "_jarvis", False):
        return
    for nombre in ("_notion_api_search", "_notion_api_query_database"):
        setattr(notion, nombre, _insistir(getattr(notion, nombre)))
    notion._notion_api_get_blocks = lambda clave, id_: list(_bloques(clave, id_, [MAX_BLOQUES]))  # type: ignore[assignment]  # noqa: SLF001
    notion._jarvis = True  # type: ignore[attr-defined]


def _insistir(pedir: Callable[..., Any], veces: int = 6) -> Callable[..., Any]:
    @functools.wraps(pedir)
    def envuelta(*args: Any, **kwargs: Any) -> Any:
        for vez in range(1, veces + 1):
            try:
                return pedir(*args, **kwargs)
            except httpx.HTTPStatusError as exc:
                if vez == veces or exc.response.status_code not in (429, 502, 503, 504):
                    raise
                pide = exc.response.headers.get("retry-after", "")
                time.sleep(min(60.0, float(pide) if pide.isdigit() else 2.0**vez))
        raise AssertionError  # el último intento siempre devuelve o falla

    return envuelta


@_insistir
def _hijos(clave: str, id_: str, cursor: str | None) -> dict[str, Any]:
    r = httpx.get(f"{notion._NOTION_API_BASE}/blocks/{id_}/children", headers=notion._notion_headers(clave),  # noqa: SLF001
                  params={"page_size": 100, **({"start_cursor": cursor} if cursor else {})}, timeout=30.0)
    r.raise_for_status()
    return dict(r.json())


def _bloques(clave: str, id_: str, quedan: list[int], nivel: int = 0) -> Iterator[dict[str, Any]]:
    """Todos los de una página, en orden, también los que van dentro de otros (columnas, desplegables, tablas)."""
    cursor = None
    while quedan[0] > 0:
        r = _hijos(clave, id_, cursor)
        for b in r.get("results", []):
            quedan[0] -= 1
            if b.get("type") == "table_row":
                celdas = [notion._extract_rich_text({"rich_text": c}) for c in b["table_row"].get("cells", [])]  # noqa: SLF001
                b = {"type": "paragraph", "paragraph": {"rich_text": [{"plain_text": " | ".join(celdas)}]}}
            yield b
            if b.get("has_children") and nivel < 4 and b.get("type") not in ("child_page", "child_database"):  # esas van aparte
                yield from _bloques(clave, b["id"], quedan, nivel + 1)
        cursor = r.get("next_cursor") if r.get("has_more") else None
        if not cursor:
            return


def _preguntar(quien: str, url: str, cabeceras: dict[str, str]) -> httpx.Response:
    try:
        r = httpx.get(url, headers=cabeceras, timeout=ESPERA_S)
    except httpx.HTTPError:
        raise ErrorConexion(f"No se ha podido hablar con {quien}. Comprueba la conexión a Internet") from None
    if r.status_code == 401:
        raise ErrorConexion(f"{quien} no acepta esa clave. Cópiala entera, sin espacios")
    if not r.is_success:
        raise ErrorConexion(f"{quien} ha contestado con el error {r.status_code}")
    return r
