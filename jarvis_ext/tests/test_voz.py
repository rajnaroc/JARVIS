"""Voz: activación por nombre, corte en frases, interrupción y motor Piper. Sin micrófono ni red."""

from __future__ import annotations

import threading
import time

import numpy as np
import pytest

from jarvis_ext import piper, voz
from jarvis_ext.config import VozConfig

SEGUNDO = np.ones(voz.HZ, dtype=np.int16)


@pytest.mark.parametrize("texto, orden", [
    ("Jarvis, abre la calculadora.", "abre la calculadora."),
    ("Oye, Harvis, ¿qué hora es?", "¿qué hora es?"),
    ("¡Carvis!", ""),
    ("y Jarvis", ""),
    ("Hey Jarvis, what time is it?", "what time is it?"),
    ("Voy a jugar a las cartas esta tarde.", None),
    ("Los servicios del sistema.", None),
    ("Ayer estuve viendo una película de Jarvis", None),  # lo nombra, pero no lo llama
    ("Arbe y vive en París.", None),
    ("", None),
])
def test_activacion(texto: str, orden: str | None) -> None:
    assert voz.orden_tras_nombre(texto) == orden


def test_frases_se_dicen_segun_llegan() -> None:
    assert list(voz.frases(iter(["Hola, soy ", "JARVIS. ¿En qué ", "te ayudo? Quedan 3.5 GB", " libres"]))) == [
        "Hola, soy JARVIS.", "¿En qué te ayudo?", "Quedan 3.5 GB libres"]


def _meter(seg: voz.Segmentador, probs: list[float]) -> list[np.ndarray]:
    bloque = np.zeros(voz.BLOQUE, dtype=np.int16)
    return [f for p in probs if (f := seg.meter(bloque, p)) is not None]


def test_segmentador() -> None:
    seg = voz.Segmentador(silencio_s=0.32)
    assert len(_meter(seg, [0.0] * 20 + [0.9] * 20 + [0.0] * 5 + [0.9] * 10 + [0.0] * 30)) == 1  # pausa corta: una frase
    assert _meter(seg, [0.0] * 10 + [0.9] * 4 + [0.0] * 30) == []  # golpe corto
    assert len(_meter(voz.Segmentador(max_s=1), [0.9] * 70)) == 2  # sin fin: se corta


class ServidorFalso:
    def __init__(self, textos: list[str], respuesta: list[str] | Exception = ["Vale, hecho."]) -> None:
        self.textos, self.respuesta, self.mensajes, self.cola = textos, respuesta, [], []

    def transcribir(self, audio: np.ndarray) -> str:
        return self.textos.pop(0)

    def responder(self, mensajes, modelo):
        self.mensajes.append(list(mensajes))
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
        yield from self.respuesta

    def sintetizar(self, texto: str):
        return SEGUNDO, voz.HZ

    def pendientes(self):
        return self.cola


class AltavozFalso:
    def __init__(self) -> None:
        self.al_sonar = lambda: None

    def decir(self, audio, hz, seguir) -> bool:
        self.al_sonar()
        return seguir()


def _conv(servidor, **cfg):
    dicho: list[str] = []
    reloj = [100.0]
    c = voz.Conversacion(VozConfig(**cfg), servidor, AltavozFalso(), "m", dicho.append, lambda: reloj[0])
    return c, dicho, reloj


def test_solo_atiende_si_lo_llaman_y_luego_sigue_la_conversacion() -> None:
    s = ServidorFalso(["qué buena tarde hace", "Jarvis, ¿qué hora es?", "¿y mañana?", "otra cosa"])
    c, dicho, reloj = _conv(s)
    c.atender(SEGUNDO)
    assert (dicho, s.mensajes) == ([], [])  # lo que no es para él no se muestra ni se manda
    c.atender(SEGUNDO)
    c.atender(SEGUNDO)  # sin nombre: conversación abierta
    assert [m["content"] for m in s.mensajes[1][1:]] == ["¿qué hora es?", "Vale, hecho.", "¿y mañana?"]
    reloj[0] += 60
    c.atender(SEGUNDO)
    assert len(s.mensajes) == 2 and c.estado is voz.Estado.DORMIDO


def test_solo_el_nombre_y_despedida() -> None:
    s = ServidorFalso(["Jarvis.", "Dime algo", "Eso es todo, gracias.", "sigue"])
    c, dicho, _ = _conv(s)
    for _ in range(4):
        c.atender(SEGUNDO)
    assert "JARVIS: Dime." in dicho and "JARVIS: Hasta luego." in dicho
    assert c.estado is voz.Estado.DORMIDO and len(s.mensajes) == 1


def test_interrumpir_calla_y_no_dice_el_resto() -> None:
    s = ServidorFalso(["Jarvis, cuéntame algo"], ["Primera frase larga. ", "Segunda frase larga. ", "Tercera."])
    c, dicho, _ = _conv(s)
    c.altavoz.al_sonar = c.interrumpir
    c.atender(SEGUNDO)
    assert [d for d in dicho if d.startswith("JARVIS")] == ["JARVIS: Primera frase larga."]
    assert c.estado is voz.Estado.ATENTO


def test_fallo_del_servidor_se_dice() -> None:
    c, dicho, _ = _conv(ServidorFalso(["Jarvis, hola"], RuntimeError("500")))
    c.atender(SEGUNDO)
    assert any("No he podido" in d for d in dicho) and not c._historial


def test_permiso_se_avisa_una_vez_y_no_se_aprueba() -> None:
    s = ServidorFalso([])
    s.cola = [{"id": "a1", "description": "borrar x"}]
    c, dicho, _ = _conv(s)
    c._avisar_permisos()
    c._avisar_permisos()
    assert sum("Necesito tu permiso" in d for d in dicho) == 1
    assert not hasattr(voz.Servidor, "aprobar")


def test_bucle_en_pausa_no_transcribe_y_activo_si() -> None:
    bloques = [np.full(voz.BLOQUE, 1, np.int16)] * 30 + [np.zeros(voz.BLOQUE, np.int16)] * 40
    for motivo, esperado in (("entrena Franky", 0), ("", 1)):
        s = ServidorFalso(["Jarvis, hola"])
        c, _, _ = _conv(s)
        voz.escuchar(c, iter(bloques), lambda b: float(b[0]), lambda: motivo)
        assert len(s.mensajes) == esperado


def test_interrupcion_desde_el_microfono() -> None:
    s = ServidorFalso(["Jarvis, cuéntame algo", "Jarvis, para"], ["Frase primera larga. ", "Frase segunda larga."])
    c, dicho, _ = _conv(s)
    sonando = threading.Event()

    def decir(audio, hz, seguir) -> bool:
        sonando.set()
        fin = time.monotonic() + 3
        while time.monotonic() < fin:
            if not seguir():
                return False
            time.sleep(0.005)
        return True

    def micro():
        si, no = np.ones(voz.BLOQUE, np.int16), np.zeros(voz.BLOQUE, np.int16)
        yield from [si] * 20 + [no] * 30
        assert sonando.wait(5)
        c.altavoz.decir = lambda *a: True if c._cortar.is_set() is False and "(interrumpido)" in dicho else decir(*a)
        for _ in range(40):
            time.sleep(0.005)
            yield si
        yield from [no] * 30

    c.altavoz.decir = decir
    voz.escuchar(c, micro(), lambda b: float(b[0]))
    assert "(interrumpido)" in dicho and "JARVIS: Hasta luego." in dicho


@pytest.mark.parametrize("texto, leido", [
    ("**Hola**, mira [la web](https://x.es)", "Hola, mira la web"),
    ("# Título\n- uno\n- dos", "Título uno dos"),
    ("Va así:\n```py\nx=1\n```", "Va así: (te dejo el código por escrito)"),
    ("Listo ✅ https://a.b/c", "Listo el enlace"),
    ("usa file_read", "usa file_read"),
])
def test_texto_hablado(texto: str, leido: str) -> None:
    assert piper.texto_hablado(texto) == leido


def test_piper_rechaza_voces_que_no_estan(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(piper, "carpeta_voces", lambda: tmp_path)
    assert not piper.PiperTTS().health()
    with pytest.raises(ValueError, match="no instalada"):
        piper.PiperTTS().synthesize("hola", voice_id="../../otra")


@pytest.mark.skipif(not piper.PiperTTS().health(), reason="voz sin descargar")
def test_piper_de_verdad() -> None:
    p = piper.PiperTTS()
    normal, rapido = p.synthesize("Hola, soy Jarvis, tu asistente."), p.synthesize("Hola, soy Jarvis, tu asistente.", speed=1.5)
    assert normal.audio[:4] == b"RIFF" and 1 < normal.duration_seconds < 6
    assert rapido.duration_seconds < normal.duration_seconds
