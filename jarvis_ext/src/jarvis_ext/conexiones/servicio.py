"""Conectar, poner al día, buscar y quitar.

- Los ajustes van en ~/.openjarvis/conexiones.json, sin claves. Las claves, en el Administrador de credenciales de Windows.
- Lo leído va al almacén de OpenJarvis (knowledge.db): ahí buscan el chat (herramientas/conexiones.py) e «Investigar».
- Un hilo lo pone al día solo. No usa la gráfica ni ningún modelo, así que también trabaja mientras entrena FrankyCoach.
- Quitar una conexión borra su clave y todo lo que se había leído de ella.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import re
import tempfile
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

from openjarvis.connectors._stubs import Document
from openjarvis.connectors.pipeline import IngestionPipeline
from openjarvis.connectors.store import KnowledgeStore
from openjarvis.connectors.sync_engine import SyncEngine

from jarvis_ext import google, nube
from jarvis_ext.conexiones import fuentes, whatsapp
from jarvis_ext.conexiones.fuentes import ErrorConexion
from jarvis_ext.config import JarvisConfig
from jarvis_ext.tiempo import sombra

log = logging.getLogger("jarvis_ext.conexiones")

# Las que se ponen al día solas, y cada cuánto.
CADA_S = {"noticias": 3600.0, "documentos": 3600.0, "github": 1800.0, "notion": 6 * 3600.0}
REINTENTO_S = 900.0  # si la última vez falló
CLAVES = {"github": "JARVIS/github", "notion": "JARVIS/notion"}
PRIVADAS = ("documentos", "archivos", whatsapp.FUENTE, "github", "notion")
MIAS = (*PRIVADAS, "noticias")

MAX_MEDIOS, MAX_LUGARES, MAX_CARPETAS = 20, 5, 10
MAX_SUBIDA = 50 * 1024 * 1024
MAX_TROZO = 1200  # letras de cada resultado

# No distinguen un texto de otro.
_VACIAS = frozenset(
    "a al algo ante como con cual cuales cuando cuanto de del desde donde el ella ellos en entre era es esa ese eso esta este esto fue ha han hay "
    "la las le les lo los me mi mis mucho muy no nos o para pero por porque que quien se ser si sin sobre son su sus te tengo tiene tu tus un una "
    "unos unas y ya yo dijo dice dime".split())


class Conexiones:
    def __init__(self, cfg: JarvisConfig, carpeta: Path | None = None, *, reloj: Callable[[], float] = time.time) -> None:
        from openjarvis.core.paths import get_config_dir

        self.cfg, self.carpeta, self._reloj = cfg, carpeta or get_config_dir(), reloj
        self._ruta = self.carpeta / "conexiones.json"
        self._candado = threading.RLock()
        self._trabajos: dict[str, threading.Event] = {}  # las que se están poniendo al día; el evento las para
        self._intentos: dict[str, float] = {}
        self._errores: dict[str, str] = {}
        self._avisos: dict[str, str] = {}
        self._vistos: dict[str, float] = {}
        self._google: threading.Event | None = None  # esperando a que des permiso en el navegador
        self._fin = threading.Event()

    # ── Ajustes y almacén ──

    def ajustes(self) -> dict[str, Any]:
        with self._candado:
            try:
                d = json.loads(self._ruta.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return {}
            except (OSError, ValueError):
                log.warning("no se entiende %s", self._ruta)
                return {}
            return d if isinstance(d, dict) else {}

    def _poner(self, id_: str, valor: dict[str, Any] | None) -> None:
        from openjarvis.security.file_utils import secure_write_json

        with self._candado:
            d = self.ajustes()
            d.pop(id_, None)
            secure_write_json(self._ruta, d if valor is None else {**d, id_: valor})

    @contextlib.contextmanager
    def _almacen(self) -> Iterator[KnowledgeStore]:
        with KnowledgeStore(self.carpeta / "knowledge.db") as almacen:
            yield almacen

    def _motor(self, almacen: KnowledgeStore) -> SyncEngine:
        # Sin vectores: calcularlos usaría la gráfica. Se busca por palabras.
        return SyncEngine(IngestionPipeline(almacen), state_db=str(self.carpeta / "sync_state.db"))

    def _sql(self, consulta: str, valores: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._almacen() as a, a._conn:  # noqa: SLF001 - igual que las rutas de OpenJarvis
            return [dict(f) for f in a._conn.execute(consulta, tuple(valores))]  # noqa: SLF001

    # ── Conectar y quitar ──

    def conectar(self, id_: str, datos: dict[str, Any]) -> None:
        """Comprueba y guarda. Lo que no valga sale como ErrorConexion y no cambia nada."""
        if id_ == "google":
            self._conectar_google(str(datos.get("cliente") or "").strip(), str(datos.get("secreto") or "").strip())
            return
        valor = {"documentos": self._carpetas, "noticias": self._medios, "tiempo": self._lugares, "github": self._con_clave, "notion": self._con_clave}[id_](id_, datos)
        if valor is None:
            self.quitar(id_)
            return
        self._poner(id_, valor)
        self._desde_cero(id_)

    def _carpetas(self, _id: str, datos: dict[str, Any]) -> dict[str, Any] | None:
        from jarvis_ext.agentes.perfil import validas

        rutas = list(dict.fromkeys(datos.get("carpetas") or []))
        for r in rutas:
            if not validas([r], self.cfg):
                raise ErrorConexion(f"JARVIS no puede leer {r}: no existe o no está en las carpetas autorizadas de jarvis.toml")
        carpetas = validas(rutas, self.cfg)
        carpetas = [c for c in carpetas if not any(c != o and c.is_relative_to(o) for o in carpetas)]  # con la de fuera basta
        if len(carpetas) > MAX_CARPETAS:
            raise ErrorConexion(f"Como mucho, {MAX_CARPETAS} carpetas. Elige una que las contenga")
        return {"carpetas": [str(c) for c in carpetas]} if carpetas else None

    def _medios(self, _id: str, datos: dict[str, Any]) -> dict[str, Any] | None:
        ya = {u: {"nombre": n, "url": u} for n, u in fuentes.MEDIOS.items()}
        ya |= {m["url"]: m for m in self.ajustes().get("noticias", {}).get("medios", [])}
        direcciones = [d.strip() for d in datos.get("medios") or [] if d.strip()]
        if len(direcciones) > MAX_MEDIOS:
            raise ErrorConexion(f"Como mucho, {MAX_MEDIOS} medios")
        medios = [ya.get(d) or fuentes.medio(d) for d in direcciones]
        return {"medios": list({m["url"]: m for m in medios}.values())} if medios else None

    def _lugares(self, _id: str, datos: dict[str, Any]) -> dict[str, Any] | None:
        lugares = [{k: x[k] for k in ("nombre", "zona", "lat", "lon")} for x in datos.get("lugares") or []]
        if len(lugares) > MAX_LUGARES:
            raise ErrorConexion(f"Como mucho, {MAX_LUGARES} sitios")
        return {"lugares": lugares} if lugares else None

    def _con_clave(self, id_: str, datos: dict[str, Any]) -> dict[str, Any]:
        clave = str(datos.get("clave") or "").strip()
        if not re.fullmatch(r"[\x21-\x7e]{10,500}", clave):
            raise ErrorConexion("Eso no parece una clave. Cópiala entera, sin espacios")
        cuenta = fuentes.entrar_en_github(clave) if id_ == "github" else fuentes.entrar_en_notion(clave)
        nube.guardar_clave(clave, CLAVES[id_])
        return {"cuenta": cuenta}

    def quitar(self, id_: str) -> str:
        """Devuelve algo que decirle al usuario, si hace falta. Si Google está esperando el permiso, solo deja de esperar."""
        if id_ == "google":
            with self._candado:
                esperaba, self._google = self._google, None
            if esperaba:
                esperaba.set()
                return ""
            return google.desconectar()
        with self._candado:
            self._poner(id_, None)
            if id_ in CLAVES:
                nube.borrar_clave(CLAVES[id_])
            self._errores.pop(id_, None)
            self._avisos.pop(id_, None)
            if parar := self._trabajos.get(id_):
                parar.set()  # al soltarlo borra él lo que haya leído
            else:
                self._borrar(id_)
        return ""

    def _borrar(self, *ids: str) -> None:
        with self._almacen() as a, self._motor(a) as motor:
            a.delete_by_sources(ids)
            for id_ in ids:
                motor.reset_checkpoint(id_)
        self._vistos.clear()

    def _conectar_google(self, cliente: str, secreto: str) -> None:
        google.comprobar_cliente(cliente, secreto)
        with self._candado:
            if self._google:
                self._google.set()  # se cerró la pestaña y se vuelve a empezar
            parar = self._google = threading.Event()
            self._errores.pop("google", None)

        def esperar() -> None:
            error = ""
            try:
                google.conectar(cliente, secreto, parar=parar)
            except google.ErrorGoogle as exc:
                error = str(exc)
            except Exception:
                log.exception("fallo al conectar Google")
                error = "Ha fallado al conectar con Google. El detalle está en el registro de JARVIS"
            with self._candado:
                if self._google is parar:
                    self._google = None
                    if error and not parar.is_set():
                        self._errores["google"] = error

        threading.Thread(target=esperar, name="jarvis-google", daemon=True).start()

    # ── Poner al día ──

    def _fuente(self, id_: str) -> fuentes.Fuente:
        a = self.ajustes()[id_]
        if id_ == "documentos":
            guardados = {f["doc_id"]: f["timestamp"] for f in self._sql(
                "SELECT doc_id, timestamp FROM knowledge_chunks WHERE source='documentos' AND chunk_index=0")}
            return fuentes.Documentos([Path(c) for c in a["carpetas"]], guardados, self._vistos)
        if id_ == "noticias":
            return fuentes.Noticias(a["medios"])
        clave = nube.leer_clave(CLAVES[id_])
        if not clave:
            raise ErrorConexion("Falta la clave: ya no está en el Administrador de credenciales de Windows. Vuelve a ponerla")
        return fuentes.GitHub(clave) if id_ == "github" else fuentes.Notion(clave)

    def _desde_cero(self, id_: str) -> None:
        """Han cambiado los ajustes: lo que se sabía de «hasta cuándo está leído» ya no vale."""
        if id_ not in CADA_S:
            return
        with self._candado:
            if parar := self._trabajos.get(id_):
                parar.set()  # al soltarlo vuelve a empezar con lo nuevo
                return
            with self._almacen() as a, self._motor(a) as motor:
                motor.reset_checkpoint(id_)
            self.actualizar(id_)

    def actualizar(self, id_: str) -> bool:
        """Lo pone al día en segundo plano. False si ya se estaba haciendo o no está conectada."""
        with self._candado:
            if id_ in self._trabajos or id_ not in CADA_S or id_ not in self.ajustes():
                return False
            parar = self._trabajos[id_] = threading.Event()
            self._intentos[id_] = self._reloj()
        threading.Thread(target=self._trabajar, args=(id_, parar), name=f"jarvis-{id_}", daemon=True).start()
        return True

    def _trabajar(self, id_: str, parar: threading.Event) -> None:
        error = aviso = ""
        try:
            fuente = self._fuente(id_)
            with self._almacen() as a, self._motor(a) as motor:
                motor.sync(fuente, cancel_event=parar)
                if not parar.is_set():
                    self._repasar_lo_guardado(a, fuente)
            aviso = fuente.aviso
        except ErrorConexion as exc:
            error = str(exc)
            log.info("%s: %s", id_, error)
        except Exception:
            error = "Ha fallado al ponerlo al día. El detalle está en el registro de JARVIS"
            log.exception("fallo al poner al día %s", id_)
        with self._candado:
            del self._trabajos[id_]
            if error or parar.is_set():
                self._vistos.clear()  # puede haber documentos leídos sin guardar
            if id_ not in self.ajustes():
                self._borrar(id_)
                return
            self._avisos[id_] = aviso
            self._errores.pop(id_, None)
            if error:
                self._errores[id_] = error
            if parar.is_set() and not self._fin.is_set():
                self._desde_cero(id_)

    def _repasar_lo_guardado(self, almacen: KnowledgeStore, fuente: fuentes.Fuente) -> None:
        """Pone el título y la fecha de ahora (el almacén solo mira si ha cambiado el texto) y borra lo que ya no está en su sitio, lo caducado y
        lo de los medios que ya no sigues."""
        id_, con = fuente.connector_id, almacen._conn  # noqa: SLF001
        with con:
            con.executemany("UPDATE knowledge_chunks SET title=?1, timestamp=?2 WHERE source=?3 AND doc_id=?4 AND (title<>?1 OR timestamp<>?2)",
                            [(titulo, cuando, id_, doc) for doc, (titulo, cuando) in fuente.leidos.items()])
            if fuente.vigentes is not None:
                hay = {f[0] for f in con.execute("SELECT DISTINCT doc_id FROM knowledge_chunks WHERE source=?", (id_,))}
                con.executemany("DELETE FROM knowledge_chunks WHERE source=? AND doc_id=?", [(id_, d) for d in hay - fuente.vigentes])
            if fuente.caduca_dias:
                con.execute("DELETE FROM knowledge_chunks WHERE source=? AND timestamp<?", (id_, self._hace(fuente.caduca_dias)))
            if isinstance(fuente, fuentes.Noticias):
                nombres = [m["nombre"] for m in fuente.medios]
                con.execute(f"DELETE FROM knowledge_chunks WHERE source=? AND author NOT IN ({_huecos(nombres)})", (id_, *nombres))

    def _hace(self, dias: float) -> str:
        return (dt.datetime.fromtimestamp(self._reloj(), dt.UTC) - dt.timedelta(days=dias)).isoformat()

    def _al_dia(self) -> dict[str, float]:
        """Cuándo se leyó bien cada una por última vez."""
        with self._almacen() as a, self._motor(a) as motor:
            puntos = {id_: motor.get_checkpoint(id_) for id_ in CADA_S}
        return {id_: dt.datetime.fromisoformat(p["last_sync"]).timestamp() for id_, p in puntos.items() if p and p["last_sync"]}

    def repasar(self) -> list[str]:
        """Pone al día las que toque."""
        conectadas = [id_ for id_ in CADA_S if id_ in self.ajustes()]
        if not conectadas:
            return []
        al_dia, ahora = self._al_dia(), self._reloj()
        return [id_ for id_ in conectadas
                if ahora - max(al_dia.get(id_, 0.0), self._intentos.get(id_, 0.0)) >= (REINTENTO_S if id_ in self._errores else CADA_S[id_])
                and self.actualizar(id_)]

    def empezar(self) -> None:
        def bucle() -> None:
            espera = 15.0  # al arrancar Windows, la red tarda un poco
            while not self._fin.wait(espera):
                espera = 60.0
                try:
                    self.repasar()
                except Exception:
                    log.exception("fallo al repasar las conexiones")

        threading.Thread(target=bucle, name="jarvis-conexiones", daemon=True).start()

    def cerrar(self) -> None:
        self._fin.set()
        with self._candado:
            for parar in self._trabajos.values():
                parar.set()

    # ── Lo que subes tú ──

    def guardar_archivo(self, nombre: str, datos: bytes) -> dict[str, Any]:
        """Un documento o un chat de WhatsApp exportado: se nota por dentro."""
        from jarvis_ext.agentes import documentos
        from jarvis_ext.herramientas._base import ErrorHerramienta

        if len(datos) > MAX_SUBIDA:
            raise ErrorConexion(f"Pesa demasiado: el máximo son {MAX_SUBIDA // 1024**2} MB. Si es un chat, expórtalo sin archivos")
        if (abierto := whatsapp.abrir(nombre, datos)) and (mensajes := whatsapp.leer(abierto[1])):
            chat = whatsapp.nombre_de(abierto[0], mensajes)
            self._guardar(whatsapp.documentos(chat, mensajes))
            return {"tipo": "whatsapp", "nombre": chat, "mensajes": len(mensajes)}
        ext = Path(nombre).suffix.casefold()
        if ext == ".zip":
            raise ErrorConexion("En ese .zip no hay ningún chat de WhatsApp exportado")
        if ext not in fuentes.EXTENSIONES:
            raise ErrorConexion("Ese tipo de archivo no lo sé leer. Valen Word, Excel, PDF, texto y los chats que exporta WhatsApp")
        with tempfile.TemporaryDirectory(prefix="jarvis-") as d:
            ruta = Path(d) / documentos.nombre_limpio(Path(nombre).name)
            ruta.write_bytes(datos)
            try:
                texto = documentos.leer(ruta)
            except ErrorHerramienta as exc:
                raise ErrorConexion(str(exc)) from None
        return self.guardar_texto(Path(nombre).name, texto)

    def guardar_texto(self, titulo: str, texto: str) -> dict[str, Any]:
        """Uno con el mismo título lo sustituye."""
        titulo = " ".join((titulo.strip() or texto.strip().split("\n", 1)[0]).split())[:120]
        if not texto.strip():
            raise ErrorConexion("No hay nada que guardar")
        self._sql("DELETE FROM knowledge_chunks WHERE source='archivos' AND title=?", (titulo,))
        self._guardar([Document(doc_id=f"archivos:{uuid.uuid4().hex[:12]}", source="archivos", doc_type="document", content=texto, title=titulo,
                                timestamp=dt.datetime.fromtimestamp(self._reloj(), dt.UTC))])
        return {"tipo": "documento", "nombre": titulo}

    def _guardar(self, docs: Iterable[Document]) -> None:
        with self._almacen() as a:
            IngestionPipeline(a).ingest(docs)

    def borrar_archivo(self, id_: str) -> bool:
        columna = "thread_id" if id_.startswith(f"{whatsapp.FUENTE}:") else "doc_id"
        fuente = whatsapp.FUENTE if columna == "thread_id" else "archivos"
        hay = bool(self._sql(f"SELECT 1 FROM knowledge_chunks WHERE source=? AND {columna}=? LIMIT 1", (fuente, id_)))
        self._sql(f"DELETE FROM knowledge_chunks WHERE source=? AND {columna}=?", (fuente, id_))
        return hay

    # ── Buscar ──

    def buscar(self, texto: str, donde: Iterable[str], *, dias: int = 0, maximo: int = 6) -> list[dict[str, Any]]:
        """Los trozos que más se parecen; sin texto, lo último. Como mucho dos de cada documento."""
        donde, desde, raices = tuple(donde), self._hace(dias) if dias else "", _raices(texto)
        if raices:
            consulta = " OR ".join(f'"{r}"*' if len(r) > 3 else f'"{r}"' for r in raices)
            filas = self._sql(
                "SELECT k.source, k.doc_id, k.title, k.author, k.timestamp, k.url, k.content FROM knowledge_fts "
                "JOIN knowledge_chunks k ON knowledge_fts.rowid = k.rowid "
                f"WHERE knowledge_fts MATCH ? AND k.source IN ({_huecos(donde)}) AND k.timestamp >= ? "
                "ORDER BY bm25(knowledge_fts, 1.0, 2.0, 1.0) LIMIT ?", (consulta, *donde, desde, maximo * 5))
        else:
            filas = self._sql(
                "SELECT source, doc_id, title, author, timestamp, url, content FROM knowledge_chunks "
                f"WHERE source IN ({_huecos(donde)}) AND chunk_index = 0 AND timestamp >= ? ORDER BY timestamp DESC LIMIT ?", (*donde, desde, maximo))
        veces: Counter[str] = Counter()
        salida = []
        for f in filas:
            veces[f["doc_id"]] += 1
            if veces[f["doc_id"]] <= 2:
                salida.append({**f, "content": _recorte(f["content"], raices), "cuando": dt.datetime.fromisoformat(f["timestamp"]).astimezone()})
        return salida[:maximo]

    def conectadas(self) -> list[str]:
        """Las que tienen algo dentro o lo van a tener."""
        a = self.ajustes()
        con_datos = {f["source"] for f in self._sql("SELECT DISTINCT source FROM knowledge_chunks")}
        return [id_ for id_ in MIAS if id_ in a or id_ in con_datos]

    def problemas(self, ids: Iterable[str]) -> dict[str, str]:
        with self._candado:
            return {id_: self._errores[id_] for id_ in ids if id_ in self._errores}

    # ── Lo que se enseña ──

    def ver(self) -> dict[str, Any]:
        a, al_dia = self.ajustes(), self._al_dia()
        cuantos = {f["source"]: f["n"] for f in self._sql("SELECT source, COUNT(DISTINCT doc_id) AS n FROM knowledge_chunks GROUP BY source")}
        with self._candado:
            def marcha(id_: str) -> dict[str, Any]:
                return {"conectada": id_ in a, "actualizando": id_ in self._trabajos, "al_dia": al_dia.get(id_), "guardados": cuantos.get(id_, 0),
                        "error": self._errores.get(id_, ""), "aviso": self._avisos.get(id_, "")}

            return {
                "google": {"conectada": google.conectado(), "cuenta": google.cuenta(), "esperando": self._google is not None,
                           "error": self._errores.get("google", "")},
                "documentos": {**marcha("documentos"), "carpetas": a.get("documentos", {}).get("carpetas", []), "archivos": self._sql(
                    "SELECT doc_id AS id, title AS nombre, MIN(timestamp) AS cuando FROM knowledge_chunks WHERE source='archivos' GROUP BY doc_id ORDER BY cuando DESC")},
                "whatsapp": {"chats": self._sql(
                    "SELECT thread_id AS id, title AS nombre, MIN(timestamp) AS desde, MAX(timestamp) AS hasta FROM knowledge_chunks "
                    "WHERE source='whatsapp' GROUP BY thread_id ORDER BY hasta DESC")},
                "noticias": {**marcha("noticias"), "medios": a.get("noticias", {}).get("medios", []),
                             "sugeridos": [{"nombre": n, "url": u} for n, u in fuentes.MEDIOS.items()]},
                "tiempo": {"conectada": "tiempo" in a, "lugares": a.get("tiempo", {}).get("lugares", [])},
                "github": {**marcha("github"), "cuenta": a.get("github", {}).get("cuenta", "")},
                "notion": {**marcha("notion"), "cuenta": a.get("notion", {}).get("cuenta", "")},
                "restos": self.restos(),
            }

    def restos(self) -> dict[str, Any]:
        """Lo que dejó la página de antes: claves en archivos sin cifrar y cosas leídas que ya no usa nadie."""
        carpeta = self.carpeta / "connectors"
        claves = sorted(p.stem for p in carpeta.glob("*.json")) if carpeta.is_dir() else []
        n = self._sql(f"SELECT COUNT(DISTINCT doc_id) AS n FROM knowledge_chunks WHERE source NOT IN ({_huecos(MIAS)})", MIAS)[0]["n"]
        return {"claves": claves, "guardados": n}

    def borrar_restos(self) -> None:
        for nombre in self.restos()["claves"]:
            (self.carpeta / "connectors" / f"{nombre}.json").unlink(missing_ok=True)
        self._sql(f"DELETE FROM knowledge_chunks WHERE source NOT IN ({_huecos(MIAS)})", MIAS)


def _huecos(valores: Iterable[Any]) -> str:
    return ",".join("?" for _ in valores)


def _raices(texto: str) -> list[str]:
    """Las palabras que distinguen un texto de otro, sin la terminación: «facturas» encuentra «factura»."""
    salida = []
    for p in dict.fromkeys(re.findall(r"\w+", sombra(texto))):
        if len(p) > 1 and p not in _VACIAS:
            raiz = re.sub(r"(?:[aeo]s?|s)$", "", p) if len(p) > 4 else p
            salida.append(raiz if len(raiz) > 3 else p)
    return salida


def _recorte(texto: str, raices: list[str]) -> str:
    """La parte donde sale lo que se busca."""
    if len(texto) <= MAX_TROZO:
        return texto
    s = sombra(texto)
    ini = max(0, min((i for r in raices if (i := s.find(r)) >= 0), default=0) - MAX_TROZO // 4)
    return ("…" if ini else "") + texto[ini:ini + MAX_TROZO].strip() + ("…" if ini + MAX_TROZO < len(texto) else "")


_activas: Conexiones | None = None


def instalar(conexiones: Conexiones | None) -> None:
    global _activas
    _activas = conexiones


def actuales() -> Conexiones:
    """Las del servidor; en la consola, unas que solo buscan en lo que ya hay."""
    global _activas
    if _activas is None:
        from jarvis_ext import config

        _activas = Conexiones(config.cargar())
    return _activas
