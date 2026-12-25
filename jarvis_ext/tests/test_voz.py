"""Voz: activación por nombre, corte en frases, interrupción y motor Piper. Sin micrófono ni red."""

from __future__ import annotations

import numpy as np
import pytest

from jarvis_ext import piper, voz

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
    ("El Jarvis este no funciona.", None),
    ("Tómate el jarvis antes de dormir.", None),
    ("Para, Jarvis, déjalo", "déjalo"),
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
    def __init__(self, respuesta: list[str] | Exception = ["Vale, hecho."]) -> None:
        self.respuesta, self.mensajes, self.cola = respuesta, [], []

    def responder(self, mensajes, modelo):
        self.mensajes.append([m["content"] for m in mensajes])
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


class Mesa:
    def __init__(self, servidor: ServidorFalso | None = None, **k) -> None:
        self.s, self.dicho, self.estados, self.permisos = servidor or ServidorFalso(), [], [], []
        self.c = voz.Conversacion(self.s, AltavozFalso(), "m", self.dicho.append, lambda *e: self.estados.append(e),
                                  al_pedir_permiso=lambda: self.permisos.append(1), **k)

    def oye(self, accion: str, texto: str = "") -> None:
        self.c.hacer(accion, texto, self.c.interrumpir())


def test_un_turno_y_el_hilo_de_la_conversacion() -> None:
    m = Mesa()
    m.oye("orden", "¿qué hora es?")
    assert m.estados == [("ocupado", False), ("hablando", False), ("libre", True)]  # al acabar no hace falta el nombre
    m.oye("orden", "¿y mañana?")
    assert m.s.mensajes[-1] == ["¿qué hora es?", "Vale, hecho.", "¿y mañana?"]
    m.oye("despedida", "eso es todo")
    assert m.dicho[-1] == "JARVIS: Hasta luego." and m.estados[-1] == ("libre", False)
    m.oye("orden", "hola")
    assert m.s.mensajes[-1] == ["hola"]  # la conversación anterior se ha cerrado
    m.oye("llamada")
    assert m.dicho[-2:] == ["Tú: Jarvis", "JARVIS: Dime."]


def test_interrumpir_calla_y_no_dice_el_resto() -> None:
    m = Mesa(ServidorFalso(["Primera frase larga. ", "Segunda frase larga. ", "Tercera."]))
    m.c.altavoz.al_sonar = m.c.interrumpir
    m.oye("orden", "cuéntame algo")
    assert [d for d in m.dicho if d.startswith("JARVIS")] == ["JARVIS: Primera frase larga."] and "(interrumpido)" in m.dicho
    assert ("libre", True) not in m.estados  # quien interrumpe ya ha puesto el estado nuevo


def test_un_turno_viejo_no_llega_a_empezar() -> None:
    m = Mesa()
    viejo = m.c.interrumpir()
    m.c.interrumpir()
    m.c.hacer("orden", "algo", viejo)
    assert m.dicho == m.estados == m.s.mensajes == []


def test_fallo_del_servidor_se_dice() -> None:
    m = Mesa(ServidorFalso(RuntimeError("500")))
    m.oye("orden", "hola")
    assert any("No he podido" in d for d in m.dicho) and not m.c._historial and m.estados[-1] == ("libre", True)


def test_permiso_se_avisa_una_vez_y_no_se_aprueba() -> None:
    m = Mesa()
    m.s.cola = [{"id": "a1", "description": "borrar x"}]
    m.c._avisar_permisos(m.c.turno)
    m.c._avisar_permisos(m.c.turno)
    assert sum("Necesito tu permiso" in d for d in m.dicho) == len(m.permisos) == 1
    assert not any("aprob" in x or "approve" in x for x in dir(voz.Servidor))


def test_el_tono_suena_solo_si_se_pide() -> None:
    for tono, veces in ((True, 2), (False, 1)):
        m, sonidos = Mesa(tono=tono), []
        m.c.altavoz.al_sonar = lambda sonidos=sonidos: sonidos.append(1)
        m.oye("orden", "hola")
        assert len(sonidos) == veces


class MicroFalso:
    """Un `sounddevice` que da unos bloques y se queda mudo, como al desenchufarlo."""

    class PortAudioError(Exception): ...

    def __init__(self, abre: list[bool]) -> None:
        self.abre, self.abiertos, self.reinicios = abre, 0, 0

    def InputStream(self, *, callback, **_):  # noqa: N802 - se llama así
        import contextlib

        if not self.abre.pop(0):
            raise self.PortAudioError("no hay micrófono")
        self.abiertos += 1
        for _i in range(3):
            callback(np.full((voz.BLOQUE, 1), self.abiertos, np.int16), 0, None, None)
        return contextlib.nullcontext()

    def _terminate(self) -> None: ...

    def _initialize(self) -> None:
        self.reinicios += 1


def test_si_el_micro_se_queda_mudo_lo_abre_otra_vez(monkeypatch) -> None:
    import sys

    sd = MicroFalso([True, False, True])
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    recibido = voz.microfono("", reintento_s=0.05)
    assert [int(next(recibido)[0]) for _ in range(6)] == [1, 1, 1, 2, 2, 2] and sd.reinicios == 2
    recibido.close()


def test_sin_micro_lo_dice_al_empezar(monkeypatch) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "sounddevice", MicroFalso([False]))
    with pytest.raises(SystemExit, match="micrófono"):
        next(voz.microfono(""))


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
