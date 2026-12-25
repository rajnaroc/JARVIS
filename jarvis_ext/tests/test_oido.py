"""El filtro del nombre. Con el modelo real se mide en scripts/comparar_oido.py."""

from __future__ import annotations

import types

import numpy as np
import pytest

from jarvis_ext import oido
from jarvis_ext.oido import Nombre


@pytest.mark.parametrize("texto", ["Jarvis, abre", "¿Harlis, cuánto es", "Oye, Jambis abre", "Oñezanvis abre la calcul", "Canvas, eso es todo",
                                   "Venga, ya habis dime", "Oye, Humvis, abre", "Yardis, Recuérdame"])
def test_como_se_oye_jarvis_con_la_escucha_corta(texto) -> None:
    assert oido.suena_a_jarvis(texto)


@pytest.mark.parametrize("texto", ["", "...", "Me voy a dar una ducha", "El servicio de autobuses", "Buenas noches a todos", "Gracias por llamar",
                                   "Cuéntame la historia de Roma y luego llama a Jarvis"])
def test_lo_demas(texto) -> None:
    assert not oido.suena_a_jarvis(texto)


def test_cuando_la_transcripcion_entera_se_come_el_nombre() -> None:
    claro, quiza = Nombre.CLARO, Nombre.QUIZA
    assert oido.orden("¿Cuánto es 12 por 12?", claro) == "¿Cuánto es 12 por 12?"
    assert oido.orden("¿Cuánto es 12 por 12?", quiza) is None
    assert oido.orden("Jarvis, pausa", quiza) == "pausa"
    assert oido.orden("Javi, ven a la mesa", claro) is None  # la escucha corta se equivocó: lo que ha dicho es Javi
    assert oido.orden("", claro) == ""  # solo el nombre


@pytest.mark.parametrize(("oye", "vale"), [
    ([" Jarvis", " ¿Y a Arvis, cuánto"], Nombre.CLARO), ([" Carvis Carvis", ""], Nombre.CLARO), ([" Karmis, cuál es", ""], Nombre.CLARO),
    ([" Hermes, eso es todo", " Jambis eso"], Nombre.QUIZA), ([" ¿Qué tiempo hace?", " Me voy a dar"], Nombre.NO)])
def test_valorar(oye, vale) -> None:
    assert oido.valorar(oye) is vale


def test_la_probabilidad_cuenta_aunque_no_lo_escriba() -> None:
    nada = [" ¿Qué día soy?", ""]
    assert [oido.valorar(nada, p) for p in (-4, -10, -20)] == [Nombre.CLARO, Nombre.QUIZA, Nombre.NO]


def test_iguala_el_volumen_sin_amplificar_un_silencio() -> None:
    """Con un modelo de mentira: qué audio le llega y qué hace con lo que contesta."""
    visto: list[np.ndarray] = []

    class Modelo:
        hf_tokenizer = feature_extractor = None

        def __init__(self) -> None:
            self.model = types.SimpleNamespace(
                is_multilingual=True, generate=lambda *_a, **_k: [types.SimpleNamespace(sequences_ids=[[1, 2, 99]])],
                align=lambda *_a: [types.SimpleNamespace(text_token_probs=[0.5, 0.5])])
            self.feature_extractor = lambda x, padding: visto.append(x) or np.zeros((80, 301), np.float32)

        def encode(self, rasgos: np.ndarray) -> str:
            assert rasgos.shape == (80, 300)
            return "sonido"

        def get_prompt(self, *_a: object, **_k: object) -> list[int]:
            return [0]

    class Idioma:
        eot, sot_sequence = 50, (0,)

        def __init__(self, *_a: object, **_k: object) -> None: ...

        def encode(self, _texto: str) -> list[int]:
            return [1, 2]

        def decode(self, ids: list[int]) -> str:
            assert ids == [1, 2]  # sin lo que no es texto
            return " Gracias"

    import faster_whisper.tokenizer as t

    modelo = Modelo()
    with pytest.MonkeyPatch.context() as m:
        m.setattr(t, "Tokenizer", Idioma)
        escuchar = oido.filtro(types.SimpleNamespace(backend_id="faster-whisper", _ensure_model=lambda: modelo))
        flojo = np.full(8_000, 1_000, np.int16)
        assert escuchar(flojo) is Nombre.CLARO  # log(0.5)*2 = -1,4
        escuchar(np.full(8_000, 3, np.int16))
    assert visto[0].shape == (48_000,) and visto[0].max() == pytest.approx(0.3) and visto[0][8_000:].max() == 0
    assert visto[1].max() < 0.01


def test_si_no_se_puede_filtrar_se_transcribe_todo(caplog) -> None:
    def rota() -> None:
        raise AttributeError("ha cambiado por dentro")

    audio = np.zeros(16_000, np.int16)
    assert oido.filtro(types.SimpleNamespace(backend_id="otro"))(audio) is Nombre.QUIZA
    assert oido.filtro(types.SimpleNamespace(backend_id="faster-whisper", _ensure_model=rota))(audio) is Nombre.QUIZA
    assert "se transcribe todo" in caplog.text
