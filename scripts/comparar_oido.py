"""El oído de «Jarvis» (oido.py) con el modelo real: a cuántas llamadas hace caso y cuánto trabajo se ahorra con lo demás.

Piper y la voz de Windows hacen de usuario, diciendo «Jarvis» y «Yarvis», a volumen normal y muy bajo. Las frases van seguidas
y pasan por el detector de voz como en la realidad: con su silencio delante y empezando en cualquier punto. Sin eso la medida
salía mejor de lo que es.

    OpenJarvis/.venv/Scripts/python.exe scripts/comparar_oido.py                 # solo la escucha corta (~1 min)
    OpenJarvis/.venv/Scripts/python.exe scripts/comparar_oido.py --entero        # y la transcripción de lo que pasa (~5 min)
    OpenJarvis/.venv/Scripts/python.exe scripts/comparar_oido.py --entero 1/2    # la primera mitad de las frases
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")

import numpy as np  # noqa: E402

CON = ["Jarvis, ¿cuánto es doce por doce?", "Oye Jarvis, abre la calculadora.", "Jarvis, eso es todo.", "Jarvis.",
       "Jarvis, recuérdame llamar al dentista el jueves a las diez y media.", "Jarvis, pausa la música.",
       "Hola Jarvis, ¿qué tiempo hace en Valencia?", "Jarvis, baja el volumen.", "Venga, Jarvis, dime qué hora es.",
       "Jarvis, ¿qué día es hoy?", "Jarvis, ¿cuál es la capital de Italia?", "Jarvis, pon música", "Oye, Jarvis, ¿me oyes?"]
SIN = ["¿Cuánta memoria libre tiene el ordenador?", "Cuéntame la historia de Roma en tres frases.", "Me voy a dar una ducha.",
       "El servicio de autobuses no funciona hoy.", "Javi, ven a la mesa, que se enfría.", "Tómate el jarabe antes de dormir.",
       "Charly García tocó anoche en Madrid.", "Ayer estuve viendo un partido y acabó en empate.", "¿Has visto mis llaves?",
       "Marvin, trae las llaves del coche.", "Yo creo que a Javier no le va a gustar.", "Buenas noches a todos.",
       "En este vídeo os voy a enseñar cómo se cambia una rueda.", "La bolsa ha cerrado hoy con pérdidas.", "Suscríbete al canal.",
       "Vamos a por el segundo gol, que todavía queda tiempo.", "No sé si vais a llegar a tiempo.", "Gracias por llamar.",
       "Pásame el mando, que voy a poner otra cosa.", "A las nueve empieza la película.", "Mañana hay que madrugar.",
       "El Gobierno ha aprobado esta mañana los presupuestos.", "Cuidado, que quema.", "¿Quién quiere más tarta?"]
# La voz de Windows, por si el modelo solo entendiera la de Piper.
WINDOWS = """Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoiceByHints('NotSet', 'NotSet', 0, [Globalization.CultureInfo]'es-ES')
$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, 'Sixteen', 'Mono')
$n = 0
foreach ($t in Get-Content -Encoding UTF8 "$env:CARPETA\\frases.txt") { $s.SetOutputToWaveFile("$env:CARPETA\\$n.wav", $f); $s.Speak($t); $n++ }
$s.Dispose()"""


def segmentos(parte: int, partes: int) -> list[tuple[bool, str, np.ndarray]]:
    """(lo llaman, descripción, lo que entrega el detector de voz)."""
    from faster_whisper.audio import decode_audio
    from openjarvis.core.registry import TTSRegistry

    from jarvis_ext import piper, voz, voz_web
    from jarvis_ext.config import VozConfig

    piper.instalar()
    azar, piper_ = np.random.default_rng(3), TTSRegistry.create("piper")
    dichas = [(True, f) for f in CON] + [(True, f.replace("Jarvis", "Yarvis")) for f in CON] + [(False, f) for f in SIN]
    dichas = dichas[parte::partes]
    audios: list[tuple[bool, str, np.ndarray]] = []
    with tempfile.TemporaryDirectory() as c:
        (Path(c) / "frases.txt").write_text("\n".join(f for _, f in dichas), encoding="utf-8-sig")
        subprocess.run(["powershell", "-NoProfile", "-Command", WINDOWS], env={**os.environ, "CARPETA": c}, check=False,
                       capture_output=True)
        for n, (con, f) in enumerate(dichas):
            fuentes = [io.BytesIO(piper_.synthesize(f, voice_id="natural").audio), *map(str, Path(c).glob(f"{n}.wav"))]
            for quien, fuente in zip(("Piper", "Windows"), fuentes, strict=False):
                x = decode_audio(fuente)
                audios += [(con, f"{quien}: {f}", x), (con, f"{quien}, muy bajo: {f}", x * 0.08 / np.abs(x).max())]
    oyente = voz_web.Oyente(VozConfig(interrumpir=False), voz.DetectorVoz())
    casos = []
    for i in azar.permutation(len(audios)):
        con, f, x = audios[i]
        x = np.concatenate([x, np.zeros(int(azar.uniform(1.2, 2.2) * voz.HZ))]) * 32767
        x = np.pad(x + azar.normal(0, 18, len(x)), (0, -len(x) % voz.BLOQUE)).clip(-32767, 32767).astype(np.int16)
        casos += [(con, f, r[0]) for b in x.reshape(-1, voz.BLOQUE) if (r := oyente.oir(b)[1])]
    return casos


def main() -> int:
    import psutil
    from openjarvis.core.registry import SpeechRegistry

    from jarvis_ext import oido, voz

    mitad = next((a for a in sys.argv[1:] if "/" in a), "1/1").split("/")
    casos = segmentos(int(mitad[0]) - 1, int(mitad[1]))
    motor = SpeechRegistry.get("faster-whisper")(model_size="small", device="cpu", compute_type="int8")
    escuchar = oido.filtro(motor)
    escuchar(casos[0][2])
    yo, inicio = psutil.Process(), time.perf_counter()
    cpu = sum(yo.cpu_times()[:2])
    oidos = [(con, f, x, escuchar(x)) for con, f, x in casos]
    tarda, gasta = time.perf_counter() - inicio, sum(yo.cpu_times()[:2]) - cpu
    for con, f, _, nombre in oidos:
        if con and nombre is oido.Nombre.NO:
            print("   se escapa:", f)
    con_nombre = [o for o in oidos if o[0]]
    normales = [o for o in oidos if not o[0]]
    print(f"Escucha corta: pasan {sum(o[3] > 0 for o in con_nombre)} de {len(con_nombre)} llamadas y {sum(o[3] > 0 for o in normales)} de "
          f"{len(normales)} frases normales. {tarda / len(casos):.2f} s y {gasta / len(casos):.2f} s de CPU por frase", flush=True)
    if "--entero" in sys.argv:
        bien = antes = falsas = 0
        inicio = time.perf_counter()
        for con, f, x, nombre in oidos:
            if not con and nombre is oido.Nombre.NO:
                continue
            texto = motor.transcribe(voz.a_wav(x), format="wav", hotwords="Jarvis").text
            llamado = nombre is not oido.Nombre.NO and oido.orden(texto, nombre) is not None
            bien, falsas = bien + (con and llamado), falsas + (llamado and not con)
            antes += con and voz.orden_tras_nombre(texto) is not None
            if con != llamado:
                print("   ", "no hace caso:" if con else "se da por aludido:", f, "->", texto[:60], flush=True)
        print(f"Con la transcripción entera: hace caso a {bien} de {len(con_nombre)} llamadas (sin la escucha corta, {antes}) y se da por "
              f"aludido en {falsas} de {len(normales)}. {time.perf_counter() - inicio:.0f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
