"""¿Han dicho «Jarvis»? Una escucha barata antes de transcribir la frase entera.

Transcribir una frase ocupa 6 núcleos casi 2 segundos, y con el micrófono siempre abierto se transcribía todo: la tele, una
llamada, una canción. Whisper reparte su trabajo en ventanas de 30 s aunque la frase dure 2. Aquí se le dan solo los 3 primeros
segundos, sin rellenar y con el volumen igualado, y se le pregunta de tres formas: qué escribe con la pista «Jarvis», qué escribe
sin ella, y qué probabilidad ve de que empiece por «Jarvis». Son 0,3 s por frase en vez de 1,9.

Además acierta más. Whisper a veces da el nombre por dicho y se lo salta («Jarvis, ¿cuánto es doce por doce?» → «¿Cuánto es
doce por doce?»), y entonces JARVIS no hacía caso. Lo que oye la escucha corta sirve para darse cuenta. Medidas:
scripts/comparar_oido.py. Es el mismo modelo ya cargado: ni más memoria ni nada que descargar.
"""

from __future__ import annotations

import difflib
import enum
import logging
import math
from collections.abc import Callable
from typing import Any

import numpy as np

from jarvis_ext import voz

log = logging.getLogger(__name__)

NOMBRE = "jarvis"
SEGUNDOS = 3
PALABRAS = 12  # trozos de palabra que se le dejan escribir: con eso ya ha salido el nombre
PARECIDO = 0.5
# Logaritmo de la probabilidad de que empiece por «Jarvis». De 96 frases normales, ninguna pasa de -6; las llamadas que se
# escapaban por el texto están entre -9 y -13.
SEGURO, POSIBLE = -6.0, -13.0
VOLUMEN = 0.3  # a cuánto se iguala el pico, de 1


class Nombre(enum.IntEnum):
    NO = 0
    QUIZA = 1  # algo se le parece: que decida la transcripción entera
    CLARO = 2


def suena_a_jarvis(texto: str) -> bool:
    """Generoso a propósito: equivocarse aquí cuesta una transcripción; callarse, una orden perdida."""
    return any(difflib.SequenceMatcher(None, p, NOMBRE).ratio() >= PARECIDO
               for p in voz.plano(texto).split()[:voz.PALABRAS_PARA_ACTIVAR + 1])


def valorar(oido: list[str], probabilidad: float = -math.inf) -> Nombre:
    if probabilidad >= SEGURO or any(voz.orden_tras_nombre(t) is not None for t in oido):
        return Nombre.CLARO
    return Nombre.QUIZA if probabilidad >= POSIBLE or any(map(suena_a_jarvis, oido)) else Nombre.NO


def orden(texto: str, oido: Nombre) -> str | None:
    """La orden que hay en la transcripción entera, o None si no te llamaban."""
    tras = voz.orden_tras_nombre(texto)
    if tras is None and oido is Nombre.CLARO and not suena_a_jarvis(texto):
        return texto  # se ha comido el nombre. Si pone «Javi», no: lo que ha dicho es Javi
    return tras


def filtro(motor: Any) -> Callable[[np.ndarray], Nombre]:
    """Escucha el principio de una frase (16 kHz, int16). Con un motor que no sea faster-whisper no descarta nada."""
    if getattr(motor, "backend_id", "") != "faster-whisper" or not hasattr(motor, "_ensure_model"):
        return lambda _: Nombre.QUIZA

    def oir(audio: np.ndarray) -> tuple[list[str], float]:
        from faster_whisper.tokenizer import Tokenizer

        m = motor._ensure_model()
        idioma = Tokenizer(m.hf_tokenizer, m.model.is_multilingual, task="transcribe", language="es")
        x = np.zeros(SEGUNDOS * voz.HZ, np.float32)
        corto = audio[:len(x)].astype(np.float32)
        x[:len(corto)] = corto * VOLUMEN / max(200.0, float(np.abs(corto).max(initial=0)))  # 200: no amplifica un silencio
        sonido = m.encode(np.ascontiguousarray(m.feature_extractor(x, padding=0)[:, :SEGUNDOS * 100]))
        textos = []
        for pista in (NOMBRE.capitalize(), None):
            prompt = m.get_prompt(idioma, [], without_timestamps=True, hotwords=pista)
            r = m.model.generate(sonido, [prompt], beam_size=1, max_length=len(prompt) + PALABRAS)[0]
            textos.append(str(idioma.decode([t for t in r.sequences_ids[0] if t < idioma.eot])))
        probs = m.model.align(sonido, list(idioma.sot_sequence), [idioma.encode(f" {NOMBRE.capitalize()}")], [SEGUNDOS * 50])[0]
        return textos, sum(math.log(max(p, 1e-9)) for p in probs.text_token_probs)

    def escuchar(audio: np.ndarray) -> Nombre:
        try:
            return valorar(*oir(audio))
        except Exception as exc:  # noqa: BLE001 - usa piezas internas: si cambian, se vuelve a transcribir todo
            log.warning("el filtro del nombre no funciona (%s): se transcribe todo", type(exc).__name__)
            return Nombre.QUIZA

    return escuchar
