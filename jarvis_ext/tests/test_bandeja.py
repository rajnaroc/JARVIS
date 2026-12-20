"""Tests del icono junto al reloj y del atajo de teclado."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from jarvis_ext import bandeja, config
from jarvis_ext.bandeja import MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT, AtajoNoValido, leer_atajo

ICONO = config.raiz() / "OpenJarvis" / "frontend" / "public" / "favicon.ico"


@pytest.mark.parametrize("texto, esperado", [
    ("Ctrl+Alt+J", (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("J"))),
    ("ctrl + mayús + 5", (MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, ord("5"))),
    ("Alt+F12", (MOD_ALT | MOD_NOREPEAT, 0x7B)),
    ("", None),
])
def test_leer_atajo(texto, esperado):
    assert leer_atajo(texto) == esperado


@pytest.mark.parametrize("texto", ["J", "Mayús+J", "Win+J", "Ctrl+Ñ", "Ctrl+F13", "Super+J", "Ctrl+Alt+Espacio"])
def test_atajos_no_validos(texto):
    with pytest.raises(AtajoNoValido):
        leer_atajo(texto)


def test_la_config_trae_ctrl_alt_j():
    assert config.cargar().bandeja.atajo == "Ctrl+Alt+J"


def test_reconoce_la_ventana_de_jarvis():
    assert bandeja.es_la_ventana("JARVIS", "Chrome_WidgetWin_1")
    assert bandeja.es_la_ventana("(1) Permiso pendiente · JARVIS", "Chrome_WidgetWin_1")
    assert not bandeja.es_la_ventana("JARVIS - Personal: Microsoft Edge", "Chrome_WidgetWin_1")
    assert not bandeja.es_la_ventana("JARVIS", "Notepad")


class Lanzador(bandeja.Lanzador):
    def __init__(self, arrancando: bool = False) -> None:
        super().__init__()
        self._arrancando, self.veces = arrancando, 0

    def arrancando(self) -> bool:
        return self._arrancando

    def lanzar(self) -> None:
        self.veces += 1


def test_si_esta_abierta_la_trae_al_frente():
    traidas: list[int] = []
    lanzador = Lanzador()
    assert bandeja.mostrar(lambda: 42, traidas.append, lanzador) == "al frente"
    assert traidas == [42] and lanzador.veces == 0


def test_si_esta_cerrada_la_abre_una_sola_vez():
    assert bandeja.mostrar(lambda: None, lambda _: None, lanzador := Lanzador()) == "abierta"
    assert lanzador.veces == 1
    assert bandeja.mostrar(lambda: None, lambda _: None, ocupado := Lanzador(arrancando=True)) == "ya se está abriendo"
    assert ocupado.veces == 0


def test_resumen_sin_servidor():
    assert bandeja.resumen("http://127.0.0.1:9", espera_s=0.5) == "Servidor parado"


def test_el_lanzador_abre_jarvisx_app():
    orden = bandeja.Lanzador().orden
    assert Path(orden[0]).name == "pythonw.exe" and orden[1:] == ["-m", "jarvis_ext.cli", "app"]


def test_icono_y_atajo_de_verdad_en_windows():
    """Crea el icono, registra un atajo raro, le pide abrir desde fuera como haría otra copia y lo quita."""
    lanzador = Lanzador()
    b = bandeja.Bandeja("Ctrl+Alt+Mayús+F11", ICONO, lanzador)
    b.abrir = lambda: lanzador.lanzar()  # type: ignore[method-assign] - sin buscar ventanas de verdad
    listo = threading.Event()

    def hilo() -> None:
        b.crear()
        listo.set()
        b.bucle()

    t = threading.Thread(target=hilo, daemon=True)
    t.start()
    assert listo.wait(5)
    assert b.atajo is not None  # el atajo se ha registrado
    assert b.u.FindWindowW(bandeja.CLASE, None) == b.hwnd
    assert bandeja.avisar_a_la_otra()
    limite = time.monotonic() + 5
    while lanzador.veces == 0 and time.monotonic() < limite:
        time.sleep(0.05)
    assert lanzador.veces == 1
    b.u.PostMessageW(b.hwnd, 0x0010, 0, 0)  # WM_CLOSE: quita el icono y acaba el bucle
    t.join(5)
    assert not t.is_alive()
    assert not b.u.FindWindowW(bandeja.CLASE, None)
    assert not bandeja.avisar_a_la_otra()
