"""Voz de JARVIS en el servidor: Piper como motor de OpenJarvis y Whisper en español.

Piper va en la CPU y en local. Se registra como un motor más de OpenJarvis (TTSRegistry), así que
lo usan sus rutas de siempre: /v1/speech/synthesize y /v1/speech/tts/health. Lo que dice sale con el
timbre elegido en Ajustes (timbre.py); para oír otro sin elegirlo, su nombre vale como `voice_id`.
"""

from __future__ import annotations

import functools
import io
import re
import threading
import wave
from pathlib import Path
from typing import Any

from openjarvis.speech.tts import TTSBackend, TTSResult

from jarvis_ext import timbre

VOZ_POR_DEFECTO = "es_ES-davefx-medium"


def carpeta_voces() -> Path:
    from openjarvis.core.paths import get_config_dir

    return get_config_dir() / "voz"


def texto_hablado(texto: str) -> str:
    """Quita lo que no se puede leer en voz alta: código, enlaces, marcas de formato y emojis."""
    texto = re.sub(r"```.*?(```|$)", " (te dejo el código por escrito) ", texto, flags=re.S)
    texto = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", texto)
    texto = re.sub(r"https?://\S+", "el enlace", texto)
    texto = re.sub(r"^\s*(#{1,6}|[-*+]|>)\s+", "", texto, flags=re.M)
    texto = re.sub(r"[*`~|]|__", "", texto)
    texto = re.sub("[\U0001F000-\U0001FAFF☀-➿️]", "", texto)
    return re.sub(r"\s+", " ", texto).strip()


class PiperTTS(TTSBackend):
    """Síntesis con Piper (ONNX, CPU). La voz se carga la primera vez que se usa."""

    backend_id = "piper"

    def __init__(self) -> None:
        self._voces: dict[str, Any] = {}
        self._lock = threading.Lock()

    def available_voices(self) -> list[str]:
        return sorted(p.stem for p in carpeta_voces().glob("*.onnx") if p.with_name(p.name + ".json").exists())

    def health(self) -> bool:
        return bool(self.available_voices())

    def _voz(self, voz: str) -> Any:
        if voz not in self._voces:
            # El nombre llega por la API: solo vale si es una de las instaladas (nada de rutas).
            if voz not in self.available_voices():
                raise ValueError(f"voz no instalada: {voz}")
            from piper_tts import PiperVoice

            self._voces[voz] = PiperVoice.load(str(carpeta_voces() / f"{voz}.onnx"))
        return self._voces[voz]

    def synthesize(self, text: str, *, voice_id: str = "", speed: float = 1.0,
                   output_format: str = "wav") -> TTSResult:
        from piper_tts import SynthesisConfig

        pedido = voice_id in timbre.TIMBRES
        t = timbre.TIMBRES[voice_id if pedido else timbre.elegido()]
        nombre = VOZ_POR_DEFECTO if pedido or not voice_id else voice_id
        salida = io.BytesIO()
        with self._lock:
            voz = self._voz(nombre)
            c, hz = voz.config, voz.config.sample_rate
            ajustes = SynthesisConfig(
                length_scale=(c.length_scale or 1.0) * timbre.factor(t) / t.ritmo / min(max(speed, 0.5), 2.0),
                noise_scale=c.noise_scale * t.variedad, noise_w_scale=c.noise_w_scale * t.variedad)
            with wave.open(salida, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(hz)
                for frase in voz.synthesize(texto_hablado(text) or ".", ajustes):  # de una en una: leer algo largo no llena la memoria
                    w.writeframes(timbre.aplicar(frase.audio_int16_array, hz, t).tobytes())
                muestras = w.getnframes()
        return TTSResult(audio=salida.getvalue(), format="wav", duration_seconds=muestras / hz,
                         voice_id=nombre, sample_rate=hz)


def hilos_whisper() -> int:
    import psutil

    return max(4, (psutil.cpu_count(logical=False) or 4) - 2)


def instalar() -> None:
    """Registra Piper y hace que Whisper use el idioma de la config (el servidor no se lo pasaba)."""
    import openjarvis.speech  # noqa: F401 - registra los motores de OpenJarvis
    from openjarvis.core.config import load_config
    from openjarvis.core.registry import TTSRegistry
    from openjarvis.speech import faster_whisper
    from openjarvis.speech.faster_whisper import FasterWhisperBackend

    if not TTSRegistry.contains("piper"):
        TTSRegistry.register("piper")(PiperTTS)

    original = FasterWhisperBackend.transcribe
    if getattr(original, "_jarvis", False):
        return
    idioma = load_config().speech.language

    @functools.wraps(original)
    def transcribe(self: Any, audio: bytes, *, language: str | None = None, **resto: Any) -> Any:
        return original(self, audio, language=language or idioma or None, **resto)

    transcribe._jarvis = True  # type: ignore[attr-defined]
    FasterWhisperBackend.transcribe = transcribe
    # Sin decírselo usa 4. Con 6 de los 8 núcleos: de 1,9 a 1,7 s por frase (scripts/comparar_whisper.py).
    if faster_whisper.WhisperModel is not None:
        faster_whisper.WhisperModel = functools.partial(faster_whisper.WhisperModel, cpu_threads=hilos_whisper())
