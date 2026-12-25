"""`jarvisx voz`: hablar con JARVIS por el micrófono, sin la ventana.

Es un cliente del servidor (`jarvisx serve` tiene que estar en marcha). Le manda el micrófono por el mismo WebSocket que la
ventana (voz_web.py), que decide qué frases iban con JARVIS; aquí se le contesta en alto. Los mismos permisos que la web.
Con `--fondo` lo lanza el icono de la bandeja (fondo.py).

El audio no sale del PC ni se guarda. Los permisos NO se aprueban por voz: solo se avisa.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import queue
import re
import threading
import time
import unicodedata
import wave
from collections import deque
from collections.abc import Callable, Iterator
from typing import Any, Protocol

import httpx
import numpy as np

from jarvis_ext.config import VozConfig

log = logging.getLogger(__name__)

HZ = 16_000
BLOQUE = 512  # 32 ms: lo que pide el detector de voz (Silero)
MS_BLOQUE = 1000 * BLOQUE / HZ

INSTRUCCION = ("El usuario te habla por voz y tu respuesta se leerá en alto: contesta en una o dos frases "
               "cortas, sin listas, tablas, código ni formato.")

# Cómo oye Whisper «Jarvis» dicho en español (medido con voz sintética: Carvis, Harvis, Yarvis, Arvis, Carbis, Karmis).
_NOMBRE = re.compile(r"\b(?:[jyhcgk]h?|ch|dj)?ar[vbm]i[sz]\b")
PALABRAS_PARA_ACTIVAR = 4  # el nombre tiene que ir al principio: «oye, Jarvis, …»
_HABLAN_DE_EL = {"el", "un", "de", "del", "al"}  # «el Jarvis este no va», y el «tómate el jarabe» mal oído
_DESPEDIDAS = {"adios", "hasta luego", "eso es todo", "nada mas", "gracias eso es todo", "eso es todo gracias", "nada gracias",
               "callate", "para", "dejalo"}


def plano(texto: str) -> str:
    sin = "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", sin)).strip()


def orden_tras_nombre(texto: str) -> str | None:
    """«Oye Jarvis, abre X» -> «abre X». «Jarvis» a secas -> «». Si no te llaman, None."""
    palabras = texto.split()
    for i, p in enumerate(palabras[:PALABRAS_PARA_ACTIVAR]):
        if _NOMBRE.search(plano(p)):
            if i and plano(palabras[i - 1]) in _HABLAN_DE_EL:
                return None
            orden = " ".join(palabras[i + 1:])
            return orden if plano(orden) else ""
    return None


def es_despedida(texto: str) -> bool:
    return plano(texto) in _DESPEDIDAS


class Segmentador:
    """Parte el micrófono en frases a partir de la probabilidad de voz de cada bloque de 32 ms."""

    def __init__(self, silencio_s: float = 0.8, max_s: float = 20.0, umbral: float = 0.5) -> None:
        self.umbral = umbral
        self._fin = round(silencio_s * 1000 / MS_BLOQUE)
        self._max = round(max_s * 1000 / MS_BLOQUE)
        self._antes: deque[np.ndarray] = deque(maxlen=12)  # ~0,4 s previos, para no cortar el inicio
        self._frase: list[np.ndarray] = []
        self._seguidos = 0  # bloques seguidos con voz
        self._callado = 0
        self._con_voz = 0

    @property
    def hablando_ms(self) -> float:
        """Cuánto llevas hablando sin parar (para interrumpir)."""
        return self._seguidos * MS_BLOQUE

    def reiniciar(self) -> None:
        self._antes.clear()
        self._frase = []
        self._seguidos = self._callado = self._con_voz = 0

    def meter(self, bloque: np.ndarray, prob: float) -> np.ndarray | None:
        """Devuelve la frase completa cuando acaba; si no, None."""
        voz = prob >= self.umbral
        self._seguidos = self._seguidos + 1 if voz else 0
        if not self._frase:
            self._antes.append(bloque)
            if self._seguidos >= 3:
                self._frase = list(self._antes)
                self._callado, self._con_voz = 0, self._seguidos
            return None
        self._frase.append(bloque)
        self._con_voz += voz
        self._callado = 0 if voz else self._callado + 1
        if self._callado < self._fin and len(self._frase) < self._max:
            return None
        audio, con_voz = np.concatenate(self._frase), self._con_voz
        self.reiniciar()
        return audio if con_voz * MS_BLOQUE >= 250 else None  # menos es un golpe o una tos


class DetectorVoz:
    """Silero VAD (viene con faster-whisper), bloque a bloque."""

    def __init__(self) -> None:
        from faster_whisper.vad import get_vad_model

        self._sesion = get_vad_model().session
        self.reiniciar()

    def reiniciar(self) -> None:
        self._h = self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._contexto = np.zeros(64, dtype=np.float32)

    def __call__(self, bloque: np.ndarray) -> float:
        x = bloque.astype(np.float32) / 32768
        entrada = np.concatenate([self._contexto, x])[None, :]
        salida, self._h, self._c = self._sesion.run(None, {"input": entrada, "h": self._h, "c": self._c})
        self._contexto = x[-64:]
        return float(np.ravel(salida)[0])


def frases(trozos: Iterator[str]) -> Iterator[str]:
    """Agrupa el texto que va llegando en frases, para empezar a hablar antes de que acabe."""
    resto = ""
    for t in trozos:
        resto += t
        while m := re.search(r"(?<=[.!?…])\s+|\n+", resto):
            frase, siguiente = resto[:m.start()].strip(), resto[m.end():]
            if len(frase) < 12 and siguiente.strip() == "":
                break  # «Sí.»: espera a ver si sigue
            resto = siguiente
            if frase:
                yield frase
    if resto.strip():
        yield resto.strip()


def a_wav(audio: np.ndarray) -> bytes:
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(HZ)
        w.writeframes(audio.astype(np.int16).tobytes())
    return b.getvalue()


class Servidor:
    """Llamadas a la API de JARVIS."""

    def __init__(self, url: str) -> None:
        self.url = url
        self._c = httpx.Client(base_url=url, timeout=httpx.Timeout(300, connect=5))
        self._nube: tuple[float, str | None] = (float("-inf"), None)
        self._contestadas: deque[dict[str, str]] = deque(maxlen=12)  # preguntas que contestó la nube

    def comprobar(self) -> None:
        """Error claro si falta algo, antes de abrir el micrófono."""
        try:
            oido = self._c.get("/v1/speech/health", timeout=60).json()
            habla = self._c.get("/v1/speech/tts/health", timeout=60).json()
        except httpx.HTTPError as exc:
            raise SystemExit(f"JARVIS no responde: arranca antes `jarvisx serve` ({exc})") from None
        for nombre, r in (("reconocimiento de voz", oido), ("voz", habla)):
            if not r.get("available"):
                raise SystemExit(f"{nombre} no disponible: {r.get('reason', 'sin motivo')}")

    def orden(self, texto: str) -> str | None:
        """«Pausa», «qué hora es»…: hecho sin ningún modelo. None si no era de esas."""
        r = self._c.post("/v1/jarvis/orden", json={"texto": texto}, timeout=20)
        return r.json().get("respuesta") if r.status_code == 200 else None

    def nube(self) -> str | None:
        """Qué modelo de la nube contesta cuando le hablas, si está puesto ([freellmapi] voz)."""
        if time.monotonic() - self._nube[0] > 600:
            try:
                voz = self._c.get("/v1/jarvis/freellmapi", timeout=10).json().get("voz")
            except (httpx.HTTPError, ValueError):
                voz = None
            self._nube = (time.monotonic(), voz)
        return self._nube[1]

    def responder(self, mensajes: list[dict[str, str]], modelo: str) -> Iterator[str]:
        """Igual que en la ventana: primero las órdenes cortas, luego la nube si está puesta para la voz, y si falla, el
        modelo local."""
        pregunta = mensajes[-1]
        if hecho := self.orden(pregunta["content"]):
            yield hecho
            return
        if voz := self.nube():
            # Solo lo que ya contestó ella: las respuestas del local pueden llevar tus archivos o tu memoria.
            suyos = [m for i, m in enumerate(mensajes) if m is pregunta or any(m is x for x in self._contestadas)
                     or i and m["role"] == "assistant" and any(mensajes[i - 1] is x for x in self._contestadas)]
            empezado = False
            try:
                for trozo in self._leer("/v1/jarvis/freellmapi/chat", {"model": voz, "voz": True, "messages": suyos}):
                    empezado = True
                    yield trozo
                self._contestadas.append(pregunta)
                return
            except (httpx.HTTPError, RuntimeError) as exc:
                if empezado:
                    raise
                log.info("la nube no ha contestado (%s): lo intenta el modelo local", exc)
        yield from self._leer("/v1/chat/completions", {
            "model": modelo, "stream": True, "messages": [{"role": "system", "content": INSTRUCCION}, *mensajes]})

    def _leer(self, ruta: str, cuerpo: dict[str, Any]) -> Iterator[str]:
        with self._c.stream("POST", ruta, json=cuerpo) as r:
            if r.status_code != 200:
                raise RuntimeError(f"el servidor ha respondido {r.status_code}")
            for linea in r.iter_lines():
                if not linea.startswith("data:") or linea.endswith("[DONE]"):
                    continue
                dato = json.loads(linea[5:])
                for op in dato.get("choices") or []:
                    if texto := (op.get("delta") or {}).get("content"):
                        yield texto

    def sintetizar(self, texto: str, timbre: str = "") -> tuple[np.ndarray, int]:
        """Con la voz elegida en Ajustes, si no se dice otra."""
        r = self._c.post("/v1/speech/synthesize", json={"text": texto} | ({"voice_id": timbre} if timbre else {}))
        r.raise_for_status()
        with wave.open(io.BytesIO(r.content)) as w:
            return np.frombuffer(w.readframes(w.getnframes()), np.int16), w.getframerate()

    def pendientes(self) -> list[dict[str, Any]]:
        return self._c.get("/v1/approvals/pending", timeout=10).json()["actions"]


class Altavoz(Protocol):
    def decir(self, audio: np.ndarray, hz: int, seguir: Callable[[], bool]) -> bool:
        """Reproduce. Para en cuanto `seguir()` sea falso. Devuelve si ha sonado entero."""


_AUDIO = threading.Lock()  # no se reinicia el sonido con algo sonando


class AltavozReal:
    def __init__(self, nombre: str) -> None:
        self._nombre = nombre

    def decir(self, audio: np.ndarray, hz: int, seguir: Callable[[], bool]) -> bool:
        import sounddevice as sd

        paso = hz // 20  # 50 ms
        with _AUDIO, sd.OutputStream(samplerate=hz, channels=1, dtype="int16", device=buscar_dispositivo(self._nombre, False)) as s:
            for i in range(0, len(audio), paso):
                if not seguir():
                    s.abort()
                    return False
                s.write(audio[i:i + paso].reshape(-1, 1))
        return True


def _tono(hz: int = HZ) -> np.ndarray:
    """Dos notas suaves: «te he oído». Sin ventana no hay otra forma de saberlo mientras piensa."""
    t = np.arange(int(hz * 0.09)) / hz
    notas = [np.sin(2 * np.pi * f * t) * np.hanning(len(t)) for f in (660, 880)]
    return (np.concatenate(notas) * 4000).astype(np.int16)


class Conversacion:
    """Contesta en alto a lo que iba con JARVIS. No toca ni el micrófono ni la red directamente."""

    def __init__(self, servidor: Servidor, altavoz: Altavoz, modelo: str, mostrar: Callable[[str], None] = print,
                 contar: Callable[[str, bool], None] = lambda _estado, _atento: None, tono: bool = False,
                 al_pedir_permiso: Callable[[], None] = lambda: None) -> None:
        self.servidor, self.altavoz, self.modelo = servidor, altavoz, modelo
        self.contar = contar  # dice al servidor si está libre, ocupado o hablando
        self._mostrar, self._tono, self._al_pedir_permiso = mostrar, tono, al_pedir_permiso
        self.turno = 0  # al cambiar, lo que se estuviera diciendo se corta
        self._historial: deque[dict[str, str]] = deque(maxlen=12)
        self._avisadas: set[str] = set()

    def interrumpir(self) -> int:
        """Corta lo que esté pensando o diciendo. Devuelve el número del turno nuevo."""
        self.turno += 1
        return self.turno

    def hacer(self, accion: str, texto: str, mio: int) -> None:
        """Un turno entero: contesta y vuelve a escuchar."""
        if mio != self.turno:
            return
        self.contar("ocupado", False)
        self._mostrar(f"Tú: {texto or 'Jarvis'}")
        if accion == "llamada":
            self._decir("Dime.", mio)
        elif accion == "despedida":
            self._decir("Hasta luego.", mio)
            self._historial.clear()
        else:
            if self._tono:
                self.altavoz.decir(_tono(), HZ, lambda: mio == self.turno)
            self._responder(texto, mio)
        if mio == self.turno:
            self.contar("libre", accion != "despedida")

    def _decir(self, texto: str, mio: int) -> bool:
        if mio != self.turno:
            return False
        self._mostrar(f"JARVIS: {texto}")
        audio, hz = self.servidor.sintetizar(texto)
        self.contar("hablando", False)
        return self.altavoz.decir(audio, hz, lambda: mio == self.turno)

    def _responder(self, orden: str, mio: int) -> None:
        self._historial.append({"role": "user", "content": orden})
        cola: queue.Queue[str | Exception | None] = queue.Queue()

        def pedir(mensajes: list[dict[str, str]]) -> None:
            try:
                for f in frases(self.servidor.responder(mensajes, self.modelo)):
                    if mio != self.turno:
                        return
                    cola.put(f)
                cola.put(None)
            except Exception as exc:  # llega al hilo principal, que lo cuenta
                cola.put(exc)

        threading.Thread(target=pedir, args=(list(self._historial),), daemon=True).start()
        dicho: list[str] = []
        while mio == self.turno:
            try:
                f = cola.get(timeout=1.0)
            except queue.Empty:
                self._avisar_permisos(mio)
                continue
            if f is None:
                break
            if isinstance(f, Exception):
                log.warning("no he podido responder: %s", f)
                self._decir("No he podido responder.", mio)
                break
            dicho.append(f)
            if not self._decir(f, mio):
                break
        if mio != self.turno:
            self._mostrar("(interrumpido)")
        if dicho:
            self._historial.append({"role": "assistant", "content": " ".join(dicho)})
        else:
            self._historial.pop()  # sin respuesta, la pregunta no se arrastra

    def _avisar_permisos(self, mio: int) -> None:
        for a in self.servidor.pendientes():
            if a["id"] not in self._avisadas:
                self._avisadas.add(a["id"])
                self._mostrar(f"[permiso] {a['description']}")
                self._al_pedir_permiso()
                self._decir("Necesito tu permiso. Lo tienes en mi ventana.", mio)
                self.contar("ocupado", False)


def buscar_dispositivo(nombre: str, entrada: bool) -> int | None:
    """Número del primer dispositivo cuyo nombre contenga `nombre`. «» = el de Windows."""
    if not nombre:
        return None
    import sounddevice as sd

    canales = "max_input_channels" if entrada else "max_output_channels"
    for i, d in enumerate(sd.query_devices()):
        if d[canales] > 0 and nombre.lower() in d["name"].lower():
            return i
    raise SystemExit(f"no hay ningún {'micrófono' if entrada else 'altavoz'} que se llame «{nombre}». "
                     "Míralos con `jarvisx voz --dispositivos`")


def listar_dispositivos() -> str:
    import sounddevice as sd

    vistos: dict[tuple[str, str], None] = {}
    for d in sd.query_devices():
        if sd.query_hostapis(d["hostapi"])["name"] != "MME":
            continue  # los demás son los mismos, repetidos
        vistos[("micrófono" if d["max_input_channels"] else "altavoz", d["name"])] = None
    return "\n".join(f"{tipo:10} {nombre}" for tipo, nombre in sorted(vistos))


def escuchar(conv: Conversacion, bloques: Iterator[np.ndarray], ws: Any,
             al_cambiar: Callable[[str], None] = lambda _motivo: None) -> None:
    """Manda el micrófono al servidor y atiende lo que diga que iba con JARVIS. Acaba al acabarse los bloques o cortarse
    la conexión. `al_cambiar` recibe el motivo de la pausa, o «» cuando vuelve a escuchar."""
    from websockets.exceptions import ConnectionClosed

    trabajos: queue.Queue[tuple[str, str, int] | None] = queue.Queue()

    def trabajar() -> None:
        while (t := trabajos.get()) is not None:
            try:
                conv.hacer(*t)
            except Exception as exc:  # un fallo de red no cierra la conversación
                log.warning("fallo al contestar: %s", exc)
                conv.contar("libre", False)

    def mandar() -> None:
        with contextlib.suppress(ConnectionClosed), contextlib.closing(bloques):  # type: ignore[type-var]
            for b in bloques:
                ws.send(b.tobytes())
        ws.close()

    def contar(estado: str, atento: bool) -> None:
        with contextlib.suppress(ConnectionClosed):
            ws.send(json.dumps({"estado": estado, "atento": atento}))

    conv.contar = contar
    hilo = threading.Thread(target=trabajar, daemon=True)
    hilo.start()
    threading.Thread(target=mandar, daemon=True).start()
    try:
        for m in ws:
            d = json.loads(m)
            if d["tipo"] == "listo":
                al_cambiar("")
            elif d["tipo"] == "pausa":
                al_cambiar(d["motivo"])
                conv.interrumpir()
                contar("libre", False)
            elif d["tipo"] == "interrumpe":
                conv.interrumpir()
            elif d["tipo"] == "frase":
                trabajos.put((d["accion"], d["texto"], conv.interrumpir()))  # «Jarvis, para» o una orden nueva
            elif d["tipo"] == "error":
                log.warning("voz: %s", d["texto"])
    except ConnectionClosed:
        pass
    finally:
        conv.interrumpir()
        trabajos.put(None)
        hilo.join(10)


def conectar(url: str, fondo: bool = False) -> Any:
    from websockets.sync.client import connect

    return connect(f"{url.replace('http', 'ws', 1)}/v1/jarvis/voz{'?fondo=1' if fondo else ''}", max_size=2 ** 16)


def microfono(nombre: str, parar: Callable[[], bool] = lambda: False, reintento_s: float = 3.0) -> Iterator[np.ndarray]:
    """Bloques del micrófono. Si deja de llegar sonido (lo han desenchufado, el PC ha dormido), lo vuelve a abrir."""
    import sounddevice as sd

    primera = True
    while not parar():
        cola: queue.Queue[np.ndarray] = queue.Queue()
        try:
            with sd.InputStream(samplerate=HZ, channels=1, dtype="int16", blocksize=BLOQUE,
                                device=buscar_dispositivo(nombre, True),
                                callback=lambda datos, n, t, estado: cola.put(datos[:, 0].copy())):
                primera = False
                while not parar():
                    yield cola.get(timeout=reintento_s)
        except queue.Empty:
            log.warning("el micrófono ha dejado de dar sonido: lo abro otra vez")
        except (sd.PortAudioError, SystemExit) as exc:
            if primera:
                raise SystemExit(f"No puedo usar el micrófono: {exc}") from None
            time.sleep(reintento_s)
        with _AUDIO:  # la lista de dispositivos solo se lee al empezar
            sd._terminate()
            sd._initialize()


def main(cfg: VozConfig, argv: list[str]) -> None:
    if argv == ["--dispositivos"]:
        print(listar_dispositivos())
        return
    if argv == ["--fondo"]:
        from jarvis_ext import fondo

        raise SystemExit(fondo.main(cfg))
    if argv:
        raise SystemExit("uso: jarvisx voz [--dispositivos]")
    from openjarvis.core.config import load_config

    servidor = Servidor(cfg.servidor)
    print("Preparando la voz…", flush=True)
    servidor.comprobar()
    conv = Conversacion(servidor, AltavozReal(cfg.altavoz), load_config().intelligence.default_model,
                        mostrar=lambda s: print(s, flush=True))
    print("Di «Jarvis» y lo que quieras. Ctrl+C para salir.", flush=True)
    with conectar(cfg.servidor) as ws, contextlib.suppress(KeyboardInterrupt):
        escuchar(conv, microfono(cfg.microfono), ws, lambda m: print(f"[en pausa: {m}]" if m else "[escuchando]", flush=True))
    print("Micrófono cerrado.")
