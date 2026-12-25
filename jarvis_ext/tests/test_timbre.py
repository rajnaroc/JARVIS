"""La voz propia de JARVIS: que cambie lo que tiene que cambiar, que no sature y que se pueda elegir."""

from __future__ import annotations

import io
import wave

import numpy as np
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from jarvis_ext import piper, timbre, voz_web
from jarvis_ext.config import VozConfig

HZ = 22050
NUEVOS = [k for k in timbre.TIMBRES if k != "natural"]


def vocal(tono: float = 120.0, segundos: float = 1.0, volumen: float = 0.6) -> np.ndarray:
    """Algo parecido a una vocal: un tono con sus armónicos, entre dos silencios."""
    t = np.arange(int(HZ * segundos)) / HZ
    x = sum(np.sin(2 * np.pi * tono * k * t) / k for k in range(1, 20))
    x = x / np.max(np.abs(x)) * volumen * np.minimum(1, np.minimum(t, t[::-1]) / 0.02)
    return (np.pad(x, HZ // 10) * 32767).astype(np.int16)


def tono_de(audio: np.ndarray) -> float:
    n = 1 << 17
    e = np.abs(np.fft.rfft(audio.astype(float) * np.hanning(len(audio)), n))
    f = np.fft.rfftfreq(n, 1 / HZ)
    cerca = (f > 60) & (f < 180)  # solo el primer armónico
    return float(f[cerca][np.argmax(e[cerca])])


@pytest.fixture
def casa(tmp_path, monkeypatch):
    monkeypatch.setattr(timbre, "_archivo", lambda: tmp_path / "datos" / "voz.json")
    return tmp_path / "datos" / "voz.json"


@pytest.mark.parametrize("cual", NUEVOS)
def test_mas_grave_y_sin_saturar(cual: str) -> None:
    t = timbre.TIMBRES[cual]
    x = vocal()
    y = timbre.aplicar(x, HZ, t)
    assert y.dtype == np.int16
    assert tono_de(y) == pytest.approx(120 * timbre.factor(t), abs=1.5) and timbre.factor(t) < 0.95
    assert 30000 < np.abs(y.astype(int)).max() <= 0.951 * 32767
    # Dura lo que duraba dividido por el factor, que es lo que Piper se adelanta, y un poco más por la sala.
    assert 0 < len(y) / HZ - len(x) / HZ / timbre.factor(t) < 0.3
    assert np.abs(y[:200].astype(int)).max() < 350 and abs(int(y[-1])) < 10  # ni chasquido al empezar ni al acabar


def test_lo_flojo_se_acerca_a_lo_fuerte_y_el_ruido_baja() -> None:
    fuerte, floja = vocal(), vocal(volumen=0.15)
    ruido = (np.random.default_rng(1).standard_normal(HZ) * 20).astype(np.int16)
    x = np.concatenate([fuerte, floja, ruido]).astype(float) / 32768
    y = timbre._nivelar(x, HZ)
    n = len(fuerte)

    def fuerza(z: np.ndarray, i: int, j: int) -> float:
        return float(np.sqrt(np.mean(z[i:j] ** 2)))

    antes, luego = fuerza(x, 0, n) / fuerza(x, n, 2 * n), fuerza(y, 0, n) / fuerza(y, n, 2 * n)
    assert 1.3 < luego < antes * 0.75
    assert fuerza(y, 2 * n + 1000, len(y)) / fuerza(y, 0, n) < 0.7 * fuerza(x, 2 * n + 1000, len(x)) / fuerza(x, 0, n)


@pytest.mark.parametrize("cual", timbre.TIMBRES)
def test_casos_raros(cual: str) -> None:
    t = timbre.TIMBRES[cual]
    assert len(timbre.aplicar(np.zeros(0, np.int16), HZ, t)) == 0
    assert not timbre.aplicar(np.zeros(4000, np.int16), HZ, t).any()
    for n in (1, 7, 300):
        assert np.isfinite(timbre.aplicar(np.full(n, 1000, np.int16), HZ, t)).all()
    a, b = (timbre.aplicar(vocal(), HZ, t) for _ in range(2))
    assert np.array_equal(a, b)  # la sala lleva azar, pero siempre el mismo


def test_natural_no_toca_nada() -> None:
    x = vocal()
    assert timbre.aplicar(x, HZ, timbre.TIMBRES["natural"]) is x


def test_elegir(casa) -> None:
    assert timbre.elegido() == timbre.POR_DEFECTO
    timbre.elegir("serena")
    assert timbre.elegido() == "serena" and not list(casa.parent.glob("*.tmp"))
    with pytest.raises(ValueError):
        timbre.elegir("../otra")
    assert timbre.elegido() == "serena"
    for roto in ("{", "[]", '{"timbre": "la de antes"}', '{"timbre": 3}'):
        casa.write_text(roto, encoding="utf8")
        assert timbre.elegido() == timbre.POR_DEFECTO


def test_rutas(casa) -> None:
    router = APIRouter(prefix="/v1/jarvis")
    voz_web.anadir_rutas(router, VozConfig(), None)
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    d = c.get("/v1/jarvis/voz/timbre").json()
    assert d["elegido"] == timbre.POR_DEFECTO and [x["id"] for x in d["hay"]] == list(timbre.TIMBRES)
    assert all(x["nombre"] and x["nota"] for x in d["hay"])
    assert c.post("/v1/jarvis/voz/timbre", json={"cual": "nucleo"}).json()["elegido"] == "nucleo" == timbre.elegido()
    r = c.post("/v1/jarvis/voz/timbre", json={"cual": "la del cine"})
    assert r.status_code == 400 and "no existe" in r.json()["detail"] and timbre.elegido() == "nucleo"
    assert c.post("/v1/jarvis/voz/timbre", json={}).status_code == 422


@pytest.mark.skipif(not piper.PiperTTS().health(), reason="voz sin descargar")
def test_con_piper(casa) -> None:
    p = piper.PiperTTS()
    frase = "Todos los sistemas funcionan con normalidad."

    def leer(**k: object) -> np.ndarray:
        r = p.synthesize(frase, **k)  # type: ignore[arg-type]
        with wave.open(io.BytesIO(r.audio)) as w:
            assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, r.sample_rate)
            assert w.getnframes() / w.getframerate() == pytest.approx(r.duration_seconds)
            return np.frombuffer(w.readframes(w.getnframes()), np.int16)

    natural = leer(voice_id="natural")
    timbre.elegir("natural")
    # El servidor pide siempre la voz de la config: con ella se oye la elegida, no la de fábrica.
    assert abs(len(leer(voice_id=piper.VOZ_POR_DEFECTO)) - len(natural)) < 0.15 * len(natural)
    timbre.elegir("jarvis")
    jarvis = leer(voice_id=piper.VOZ_POR_DEFECTO)
    assert np.abs(jarvis.astype(int)).max() <= 0.951 * 32767 < np.abs(natural.astype(int)).max()
    assert 0.95 < len(jarvis) / len(natural) < 1.35  # más pausada, pero sin eternizarse
    assert len(leer(speed=1.5)) < len(jarvis)
