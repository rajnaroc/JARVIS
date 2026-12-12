"""`jarvisx voz`: hablar con JARVIS por el micrófono.

Es un cliente del servidor (`jarvisx serve` tiene que estar en marcha): aquí solo se captura el
micrófono, se detecta cuándo hablas y se reproduce la respuesta. Transcribir, pensar y sintetizar
lo hace el servidor por sus rutas de siempre, con los mismos permisos que la web.

Todo es local. El audio no se guarda. Los permisos NO se aprueban por voz: solo se avisa.
"""

from __future__ import annotations

import enum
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

# Cómo oye Whisper «Jarvis» dicho en español (medido con voz sintética: Carvis, Harvis, Yarvis, Arvis).
_NOMBRE = re.compile(r"\b(?:[jyhcg]h?|ch|dj)?arvi[sz]\b")
PALABRAS_PARA_ACTIVAR = 4  # el nombre tiene que ir al principio: «oye, Jarvis, …»
_DESPEDIDAS = {"adios", "hasta luego", "eso es todo", "nada mas", "gracias eso es todo", "eso es todo gracias", "nada gracias",
               "callate", "para", "dejalo"}


def _plano(texto: str) -> str:
    sin = "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", sin)).strip()


def orden_tras_nombre(texto: str) -> str | None:
    """«Oye Jarvis, abre X» -> «abre X». «Jarvis» a secas -> «». Si no te llaman, None."""
    palabras = texto.split()
    for i, p in enumerate(palabras[:PALABRAS_PARA_ACTIVAR]):
        if _NOMBRE.search(_plano(p)):
            orden = " ".join(palabras[i + 1:])
            return orden if _plano(orden) else ""
    return None


def es_despedida(texto: str) -> bool:
    return _plano(texto) in _DESPEDIDAS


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
        self._c = httpx.Client(base_url=url, timeout=httpx.Timeout(300, connect=5))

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

    def pausa(self) -> str:
        """Motivo de la pausa, o «» si está activo."""
        p = self._c.get("/v1/jarvis/estado", timeout=10).json()["pausa"]
        return (p["motivo"] or "en pausa") if p["activa"] else ""

    def transcribir(self, audio: np.ndarray) -> str:
        r = self._c.post("/v1/speech/transcribe", files={"file": ("voz.wav", a_wav(audio), "audio/wav")},
                         data={"hotwords": "Jarvis"})
        r.raise_for_status()
        return r.json()["text"].strip()

    def responder(self, mensajes: list[dict[str, str]], modelo: str) -> Iterator[str]:
        cuerpo = {"model": modelo, "stream": True, "messages": mensajes}
        with self._c.stream("POST", "/v1/chat/completions", json=cuerpo) as r:
            if r.status_code != 200:
                raise RuntimeError(f"el servidor ha respondido {r.status_code}")
            for linea in r.iter_lines():
                if not linea.startswith("data:") or linea.endswith("[DONE]"):
                    continue
                dato = json.loads(linea[5:])
                for op in dato.get("choices") or []:
                    if texto := (op.get("delta") or {}).get("content"):
                        yield texto

    def sintetizar(self, texto: str) -> tuple[np.ndarray, int]:
        r = self._c.post("/v1/speech/synthesize", json={"text": texto})
        r.raise_for_status()
        with wave.open(io.BytesIO(r.content)) as w:
            return np.frombuffer(w.readframes(w.getnframes()), np.int16), w.getframerate()

    def pendientes(self) -> list[dict[str, Any]]:
        return self._c.get("/v1/approvals/pending", timeout=10).json()["actions"]


class Altavoz(Protocol):
    def decir(self, audio: np.ndarray, hz: int, seguir: Callable[[], bool]) -> bool:
        """Reproduce. Para en cuanto `seguir()` sea falso. Devuelve si ha sonado entero."""


class AltavozReal:
    def __init__(self, dispositivo: int | None) -> None:
        self._dispositivo = dispositivo

    def decir(self, audio: np.ndarray, hz: int, seguir: Callable[[], bool]) -> bool:
        import sounddevice as sd

        paso = hz // 20  # 50 ms
        with sd.OutputStream(samplerate=hz, channels=1, dtype="int16", device=self._dispositivo) as s:
            for i in range(0, len(audio), paso):
                if not seguir():
                    s.abort()
                    return False
                s.write(audio[i:i + paso].reshape(-1, 1))
        return True


class Estado(enum.Enum):
    DORMIDO = "dormido"        # solo reacciona a su nombre
    ATENTO = "atento"          # conversación abierta: no hace falta el nombre
    RESPONDIENDO = "respondiendo"


class Conversacion:
    """Decide qué hacer con cada frase. No toca ni el micrófono ni la red directamente."""

    def __init__(self, cfg: VozConfig, servidor: Servidor, altavoz: Altavoz, modelo: str,
                 mostrar: Callable[[str], None] = print, reloj: Callable[[], float] = time.monotonic) -> None:
        self.cfg, self.servidor, self.altavoz, self.modelo = cfg, servidor, altavoz, modelo
        self._mostrar, self._reloj = mostrar, reloj
        self.estado = Estado.DORMIDO
        self.hablando = threading.Event()   # está sonando la respuesta
        self._cortar = threading.Event()
        self._hasta = 0.0
        self._historial: deque[dict[str, str]] = deque(maxlen=12)
        self._avisadas: set[str] = set()

    def interrumpir(self) -> None:
        if self.hablando.is_set():
            self._cortar.set()

    def atender(self, audio: np.ndarray) -> None:
        texto = self.servidor.transcribir(audio)
        if not texto:
            return
        orden = orden_tras_nombre(texto)
        if orden is None:
            # Cuenta cuándo empezaste a hablar, no cuándo se acabó de transcribir.
            if self.estado is not Estado.ATENTO or self._reloj() - len(audio) / HZ > self._hasta:
                self.estado = Estado.DORMIDO
                return  # no iba con JARVIS: ni se muestra ni se guarda
            orden = texto
        self._mostrar(f"Tú: {texto}")
        if not _plano(orden):
            self._decir("Dime.")
        elif es_despedida(orden):
            self._decir("Hasta luego.")
            self._historial.clear()
            self.estado = Estado.DORMIDO
            return
        else:
            self._responder(orden)
        self.estado = Estado.ATENTO
        self._hasta = self._reloj() + self.cfg.conversacion_s

    def _decir(self, texto: str) -> bool:
        self._cortar.clear()
        self._mostrar(f"JARVIS: {texto}")
        audio, hz = self.servidor.sintetizar(texto)
        self.hablando.set()
        try:
            return self.altavoz.decir(audio, hz, lambda: not self._cortar.is_set())
        finally:
            self.hablando.clear()

    def _responder(self, orden: str) -> None:
        self.estado = Estado.RESPONDIENDO
        self._historial.append({"role": "user", "content": orden})
        mensajes = [{"role": "system", "content": INSTRUCCION}, *self._historial]
        cola: queue.Queue[str | Exception | None] = queue.Queue()
        parar = threading.Event()

        def pedir() -> None:
            try:
                for f in frases(self.servidor.responder(mensajes, self.modelo)):
                    if parar.is_set():
                        return
                    cola.put(f)
                cola.put(None)
            except Exception as exc:  # llega al hilo principal, que lo cuenta
                cola.put(exc)

        threading.Thread(target=pedir, daemon=True).start()
        dicho: list[str] = []
        while True:
            try:
                f = cola.get(timeout=1.0)
            except queue.Empty:
                self._avisar_permisos()
                continue
            if f is None:
                break
            if isinstance(f, Exception):
                log.warning("no he podido responder: %s", f)
                self._decir("No he podido responder. Mira la ventana del servidor.")
                break
            dicho.append(f)
            if not self._decir(f):
                parar.set()
                self._mostrar("(interrumpido)")
                break
        if dicho:
            self._historial.append({"role": "assistant", "content": " ".join(dicho)})
        else:
            self._historial.pop()  # sin respuesta, la pregunta no se arrastra

    def _avisar_permisos(self) -> None:
        for a in self.servidor.pendientes():
            if a["id"] not in self._avisadas:
                self._avisadas.add(a["id"])
                self._mostrar(f"[permiso] {a['description']}")
                self._decir("Necesito tu permiso. Lo tienes en la web.")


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


def escuchar(conv: Conversacion, bloques: Iterator[np.ndarray], detector: Callable[[np.ndarray], float],
             pausa: Callable[[], str] = lambda: "", cada_s: float = 20.0) -> None:
    """Bucle principal: reparte los bloques del micrófono. Acaba cuando se acaban los bloques."""
    cfg = conv.cfg
    seg = Segmentador(cfg.silencio_s)
    trabajos: queue.Queue[np.ndarray | None] = queue.Queue()

    def trabajar() -> None:
        while (audio := trabajos.get()) is not None:
            try:
                conv.atender(audio)
            except Exception as exc:  # un fallo de red no cierra la conversación
                log.warning("fallo al atender la frase: %s", exc)
            finally:
                trabajos.task_done()

    hilo = threading.Thread(target=trabajar, daemon=True)
    hilo.start()
    motivo, revisar = "", 0.0
    for bloque in bloques:
        if time.monotonic() >= revisar:
            revisar = time.monotonic() + cada_s
            try:
                nuevo = pausa()
            except (httpx.HTTPError, KeyError, ValueError):
                nuevo = "el servidor no responde"
            if nuevo != motivo:
                motivo = nuevo
                print(f"[en pausa: {motivo}]" if motivo else "[escuchando]", flush=True)
                seg.reiniciar()
        if motivo:
            continue
        frase = seg.meter(bloque, detector(bloque))
        if cfg.interrumpir and conv.hablando.is_set() and seg.hablando_ms >= cfg.interrumpir_ms:
            conv.interrumpir()
        # Sin interrupciones (altavoces abiertos), lo que entra mientras responde es su propia voz.
        if frase is not None and (cfg.interrumpir or trabajos.unfinished_tasks == 0):
            trabajos.put(frase)
    trabajos.put(None)
    hilo.join()


def microfono(dispositivo: int | None) -> Iterator[np.ndarray]:
    import sounddevice as sd

    cola: queue.Queue[np.ndarray] = queue.Queue()
    with sd.InputStream(samplerate=HZ, channels=1, dtype="int16", blocksize=BLOQUE, device=dispositivo,
                        callback=lambda datos, n, t, estado: cola.put(datos[:, 0].copy())):
        while True:
            yield cola.get()


def main(cfg: VozConfig, argv: list[str]) -> None:
    if argv == ["--dispositivos"]:
        print(listar_dispositivos())
        return
    if argv:
        raise SystemExit("uso: jarvisx voz [--dispositivos]")
    from openjarvis.core.config import load_config

    servidor = Servidor(cfg.servidor)
    print("Preparando la voz…", flush=True)
    servidor.comprobar()
    entrada, salida = buscar_dispositivo(cfg.microfono, True), buscar_dispositivo(cfg.altavoz, False)
    conv = Conversacion(cfg, servidor, AltavozReal(salida), load_config().intelligence.default_model,
                        mostrar=lambda s: print(s, flush=True))
    print("Di «Jarvis» y lo que quieras. Ctrl+C para salir.", flush=True)
    try:
        escuchar(conv, microfono(entrada), DetectorVoz(), servidor.pausa)
    except KeyboardInterrupt:
        print("\nMicrófono cerrado.")
