"""Compara modelos de Whisper con las mismas frases: aciertos, segundos por frase y memoria. Piper hace de usuario.

    python scripts/comparar_whisper.py small turbo small:1:8      # modelo[:beam[:hilos]]

Cada modelo va en su propio proceso, en la CPU y con int8, como en JARVIS. No descarga nada.
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import time
import unicodedata

import numpy as np

FRASES = [
    "Jarvis, ¿cuánto es doce por doce?", "Jarvis, ¿qué hora es en Nueva York?", "Oye Jarvis, abre la calculadora.",
    "Jarvis, busca en internet el tiempo de mañana en Valencia.", "¿Y si le sumas seis?", "Jarvis, eso es todo.",
    "Jarvis, recuérdame llamar al dentista el jueves a las diez y media.", "¿Cuánta memoria libre tiene el ordenador?",
    "Jarvis, crea una carpeta que se llame facturas de diciembre.", "Cuéntame la historia de Roma en tres frases.",
    "Jarvis, ¿cuál es la raíz cuadrada de ciento cuarenta y cuatro?", "Jarvis, pon un temporizador de quince minutos.",
]
NUMEROS = {"12": "doce", "144": "ciento cuarenta y cuatro", "10:30": "diez y media", "15": "quince", "6": "seis", "3": "tres"}


def limpio(t: str) -> list[str]:
    for n, letras in sorted(NUMEROS.items(), key=lambda x: -len(x[0])):
        t = re.sub(rf"(?<!\d){n}(?!\d)", letras, t)
    t = unicodedata.normalize("NFD", t.lower().replace(" x ", " por "))
    return re.findall(r"[a-z0-9]+", "".join(c for c in t if not unicodedata.combining(c)))


def fallos(dicho: str, oido: str) -> int:
    """Palabras cambiadas, perdidas o añadidas."""
    a, b = limpio(dicho), limpio(oido)
    fila = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        antes, fila[0] = fila[0], i
        for j, y in enumerate(b, 1):
            antes, fila[j] = fila[j], min(fila[j] + 1, fila[j - 1] + 1, antes + (x != y))
    return fila[-1]


def audios() -> list[np.ndarray]:
    """Cada frase limpia y con ruido de fondo, a 16 kHz."""
    from faster_whisper.audio import decode_audio
    from openjarvis.core.registry import TTSRegistry

    from jarvis_ext import piper

    piper.instalar()
    voz, azar, salida = TTSRegistry.create("piper"), np.random.default_rng(7), []
    for f in FRASES:
        x = decode_audio(io.BytesIO(voz.synthesize(f, voice_id="natural").audio))
        salida += [x, (x + azar.normal(0, 0.1 * np.sqrt(np.mean(x ** 2)) * 3, len(x))).astype(np.float32)]
    return salida


def medir(que: str) -> None:
    import psutil
    from faster_whisper import WhisperModel

    nombre, beam, hilos, *_ = (que + ":5:0").split(":") if que.count(":") == 0 else (que + ":0").split(":")
    xs, yo = audios(), psutil.Process()
    antes, t = yo.memory_info().private, time.perf_counter()
    m = WhisperModel(nombre, device="cpu", compute_type="int8", cpu_threads=int(hilos), local_files_only=True)
    carga, mal, palabras, tiempos, errores = time.perf_counter() - t, 0, 0, [], []
    for i, x in enumerate([xs[0], *xs]):
        t = time.perf_counter()
        seg, _ = m.transcribe(x, language="es", hotwords="Jarvis", vad_filter=True, beam_size=int(beam))
        texto = "".join(s.text for s in seg).strip()
        if i == 0:
            continue  # la primera calienta
        tiempos.append(time.perf_counter() - t)
        dicho = FRASES[(i - 1) // 2]
        n = fallos(dicho, texto)
        mal, palabras = mal + n, palabras + len(limpio(dicho))
        if n:
            errores.append(f"{'ruido' if i % 2 == 0 else 'limpia'}: {dicho} -> {texto}")
    print(json.dumps({"que": que, "carga_s": round(carga, 1), "media_s": round(float(np.mean(tiempos)), 2),
                      "peor_s": round(max(tiempos), 2), "mal": mal, "palabras": palabras, "frases_mal": len(errores),
                      "memoria_mb": round((yo.memory_info().private - antes) / 2 ** 20), "errores": errores}))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["--uno"]:
        medir(sys.argv[2])
        sys.exit()
    for q in sys.argv[1:] or ["small", "turbo"]:
        r = subprocess.run([sys.executable, __file__, "--uno", q], capture_output=True, text=True, encoding="utf-8",
                           env={**os.environ, "HF_HUB_OFFLINE": "1", "PYTHONIOENCODING": "utf-8"})
        if r.returncode:
            print(q, "ha fallado:", r.stderr.strip().splitlines()[-1:])
            continue
        d = json.loads(r.stdout.strip().splitlines()[-1])
        print(f"{q}: {d['media_s']} s por frase (peor {d['peor_s']}), carga {d['carga_s']} s, {d['memoria_mb']} MB, "
              f"palabras mal {d['mal']} de {d['palabras']}, frases con fallo {d['frases_mal']} de {2 * len(FRASES)}", flush=True)
        for e in d["errores"]:
            print("   ", e)
