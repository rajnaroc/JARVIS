"""El timbre de JARVIS: la voz de Piper, más grave y serena, con un ligero efecto de sistema.

Es una voz propia, hecha con filtros sobre la que ya tenía (`es_ES-davefx-medium`, CC0). No copia la de ningún actor.
Se aplica a la frase ya sintetizada, así que suena igual en la ventana, en el móvil, en la terminal y con la ventana cerrada.
"""

from __future__ import annotations

import functools
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

ARCHIVO = "voz.json"
_BORDE = 512  # muestras de silencio alrededor: que el final de la frase no asome por el principio


@dataclass(frozen=True)
class Timbre:
    nombre: str
    nota: str
    semitonos: float = 0.0  # cuánto más grave
    ritmo: float = 1.0  # menos de 1, más pausada
    variedad: float = 1.0  # menos de 1, entonación y ritmo más parejos
    cuerpo: float = 0.0  # dB de más en los graves
    claridad: float = 0.0  # dB de más donde se entienden las consonantes
    reflejos: tuple[tuple[float, float], ...] = ()  # (milisegundos, volumen): tan cortos no son eco, son el toque metálico
    sala: float = 0.0  # cuánto se oye la sala
    coro: float = 0.0  # otra voz igual, casi a la vez


TIMBRES: dict[str, Timbre] = {
    "jarvis": Timbre(
        "JARVIS", "Grave y tranquila, con un ligero efecto de sistema",
        semitonos=2.0, variedad=0.8, cuerpo=2.0, claridad=3.0,
        reflejos=((5.3, 0.2), (11.9, -0.14), (19.1, 0.09)), sala=0.10, coro=0.14),
    "serena": Timbre(
        "Serena", "Un poco más grave y pausada, sin efectos",
        semitonos=1.5, ritmo=0.96, variedad=0.8, cuerpo=1.5, claridad=2.0, sala=0.05),
    "nucleo": Timbre(
        "Núcleo", "La más grave, con el efecto más marcado",
        semitonos=2.8, variedad=0.75, cuerpo=2.5, claridad=4.0,
        reflejos=((4.1, 0.34), (9.7, -0.24), (17.3, 0.17), (26.9, -0.1)), sala=0.16, coro=0.26),
    "natural": Timbre("Natural", "La de siempre, sin cambios"),
}
POR_DEFECTO = "jarvis"


# ── Cuál ──

def _archivo() -> Path:
    from openjarvis.core.paths import get_config_dir

    return get_config_dir() / ARCHIVO


def elegido() -> str:
    try:
        cual = json.loads(_archivo().read_text(encoding="utf8"))["timbre"]
    except FileNotFoundError:
        return POR_DEFECTO
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("no se puede leer %s: se usa la voz «%s»", ARCHIVO, POR_DEFECTO)
        return POR_DEFECTO
    return cual if cual in TIMBRES else POR_DEFECTO


def elegir(cual: str) -> None:
    if cual not in TIMBRES:
        raise ValueError(f"no hay ninguna voz «{cual}»")
    destino = _archivo()
    destino.parent.mkdir(parents=True, exist_ok=True)
    nuevo = destino.with_suffix(".tmp")
    nuevo.write_text(json.dumps({"timbre": cual}), encoding="utf8")
    os.replace(nuevo, destino)


# ── Cómo ──

def factor(t: Timbre) -> float:
    """Por cuánto se multiplica el tono. Piper habla ese tanto más deprisa, y al agravarla vuelve a su sitio."""
    return 2.0 ** (-t.semitonos / 12)


def aplicar(audio: np.ndarray, hz: int, t: Timbre) -> np.ndarray:
    """`audio` en int16, recién salido de Piper. Devuelve int16, sin saturar nunca."""
    if not len(audio) or t == TIMBRES["natural"]:
        return audio
    y = _agravar(audio.astype(np.float64) / 32768, factor(t))
    y = _filtrar(_nivelar(y, hz), hz, t)
    fin = min(len(y), hz // 50)
    y[-fin:] *= np.linspace(1, 0, fin)
    pico = float(np.max(np.abs(y)))
    return (y * (0.95 / pico) * 32767).astype(np.int16) if pico > 1e-4 else np.zeros(len(y), np.int16)


def _agravar(x: np.ndarray, f: float) -> np.ndarray:
    """Como un disco más lento: baja el tono y todo suena más grande. Es exacto, así que no deja ruidos."""
    x = np.pad(x, _BORDE)
    m = round(len(x) / f)
    return np.fft.irfft(np.fft.rfft(x), m) * (m / len(x))


def _nivelar(y: np.ndarray, hz: int, razon: float = 1.6) -> np.ndarray:
    """Acerca lo flojo a lo fuerte: suena más tranquila y se entiende mejor a poco volumen."""
    v = hz // 25
    acumulado = np.concatenate(([0.0], np.cumsum(np.pad(y * y, (v // 2, v - v // 2)))))
    fuerza = np.sqrt((acumulado[v:] - acumulado[:-v])[: len(y)] / v)
    media = float(np.sqrt(np.mean(np.square(fuerza)))) or 1.0
    r = fuerza / media
    # Por debajo de la décima parte ya no hay voz, solo ruido: eso se baja.
    return y * np.clip(r, 0.1, 10) ** (1 / razon - 1) * np.sqrt(np.minimum(1, r * 10))


def _filtrar(y: np.ndarray, hz: int, t: Timbre) -> np.ndarray:
    """El efecto y el tono, de una vez. El efecto va solo de los medios para arriba: los graves se quedan limpios."""
    respuesta = _efecto(hz, t)
    largo = len(y) + len(respuesta) - 1
    n = 1 << (largo - 1).bit_length()
    f = np.fft.rfftfreq(n, 1 / hz)
    f[0] = 1.0
    voz = np.fft.rfft(y, n)
    efecto = voz * np.fft.rfft(respuesta, n)
    if t.coro:
        efecto += t.coro * np.fft.rfft(_segunda_voz(y, hz), n)
    db = t.cuerpo * np.exp(-0.5 * (np.log2(f / 130) / 0.7) ** 2) + t.claridad * np.exp(-0.5 * (np.log2(f / 3200) / 0.8) ** 2)
    tono = 10 ** (db / 20) / np.sqrt(1 + (65 / f) ** 6)  # nada por debajo de 65 Hz: en un altavoz pequeño solo hace vibrar
    return np.fft.irfft((voz + efecto / np.sqrt(1 + (300 / f) ** 4)) * tono, n)[:largo]


def _segunda_voz(y: np.ndarray, hz: int) -> np.ndarray:
    """La misma, unos milisegundos después y sin ir nunca al mismo paso."""
    t = np.arange(len(y), dtype=np.float64)
    return np.interp(t - (0.013 + 0.0011 * np.sin(2 * np.pi * 0.7 * t / hz)) * hz, t, y, left=0.0)


@functools.lru_cache(maxsize=8)
def _efecto(hz: int, t: Timbre) -> np.ndarray:
    """Los reflejos y la sala, sin la voz. Siempre los mismos: el azar lleva semilla."""
    h = np.zeros(int(hz * (0.18 if t.sala else 0.03)))
    if t.sala:
        s = np.arange(len(h)) / hz
        ruido = np.convolve(np.random.default_rng(2026).standard_normal(len(h)), np.hanning(7), "same")  # sin agudos
        cola = ruido * np.exp(-s / 0.045) * np.clip((s - 0.02) / 0.01, 0, 1)
        h += cola * (t.sala / np.sqrt(np.sum(cola**2)))
    for ms, volumen in t.reflejos:
        h[round(ms * hz / 1000)] += volumen
    return h
