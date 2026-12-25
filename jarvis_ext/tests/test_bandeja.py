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


def test_los_atajos_de_la_config():
    cfg = config.cargar().bandeja
    assert (cfg.atajo, cfg.atajo_texto) == ("Ctrl+Alt+J", "Ctrl+Alt+K")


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


def test_con_la_ventana_cerrada_y_algo_pendiente_se_puede_volver_a_abrir(monkeypatch):
    """`jarvisx app` sigue vivo cuidando del servidor: el atajo tiene que abrir otra ventana."""
    from types import SimpleNamespace

    from jarvis_ext import app

    lanzador = bandeja.Lanzador(proceso=SimpleNamespace(poll=lambda: None), desde=time.monotonic() - 60)  # type: ignore[arg-type]
    monkeypatch.setattr(app, "estado_servidor", lambda: "jarvis")
    assert not lanzador.arrancando()
    monkeypatch.setattr(app, "estado_servidor", lambda: "parado")
    assert lanzador.arrancando()  # aún está arrancando el servidor
    lanzador.desde = time.monotonic()
    monkeypatch.setattr(app, "estado_servidor", lambda: "jarvis")
    assert lanzador.arrancando()  # la ventana está a punto de salir


def test_resumen_sin_servidor():
    assert bandeja.resumen("http://127.0.0.1:9", espera_s=0.5) == "Servidor parado"


def test_el_lanzador_abre_jarvisx_app():
    orden = bandeja.Lanzador().orden
    assert Path(orden[0]).name == "pythonw.exe" and orden[1:] == ["-m", "jarvis_ext.cli", "app"]


def test_icono_y_atajo_de_verdad_en_windows(monkeypatch):
    """Crea el icono, registra un atajo raro, le pide abrir desde fuera como haría otra copia y lo quita."""
    monkeypatch.setattr(bandeja, "CLASE", "JarvisBandejaDePrueba")  # el usuario puede tener el suyo abierto
    lanzador = Lanzador()
    b = bandeja.Bandeja("Ctrl+Alt+Mayús+F11", ICONO, lanzador, atajo_texto="Ctrl+Alt+Mayús+F10")
    b.abrir = lambda: lanzador.lanzar()  # type: ignore[method-assign] - sin buscar ventanas de verdad
    textos: list[int] = []
    b.texto_seleccionado = lambda: textos.append(1)  # type: ignore[method-assign] - sin tocar el portapapeles
    listo = threading.Event()

    def hilo() -> None:
        b.crear()
        listo.set()
        b.bucle()

    t = threading.Thread(target=hilo, daemon=True)
    t.start()
    assert listo.wait(5)
    assert set(b.atajos) == {bandeja.ID_ATAJO, bandeja.ID_TEXTO}  # los dos se han registrado
    assert b.u.FindWindowW(bandeja.CLASE, None) == b.hwnd
    assert bandeja.avisar_a_la_otra()
    limite = time.monotonic() + 5
    while lanzador.veces == 0 and time.monotonic() < limite:
        time.sleep(0.05)
    assert lanzador.veces == 1
    b.u.PostMessageW(b.hwnd, bandeja.WM_HOTKEY, bandeja.ID_TEXTO, 0)
    b.u.PostMessageW(b.hwnd, 0x0010, 0, 0)  # WM_CLOSE: quita el icono y acaba el bucle
    t.join(5)
    assert not t.is_alive()
    assert not b.u.FindWindowW(bandeja.CLASE, None)
    assert not bandeja.avisar_a_la_otra()
    assert textos == [1]


# --- el texto seleccionado ------------------------------------------------------

@pytest.fixture
def servidor():
    """Un servidor de mentira en un puerto libre: `s.estado` es lo que contesta y `s.recibido`, lo que le llega."""
    import json
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from types import SimpleNamespace

    s = SimpleNamespace(estado={"pausa": {"activa": False, "motivo": ""}}, recibido=[])

    class Contesta(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(s.estado).encode())

        def do_POST(self) -> None:
            s.recibido.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_: object) -> None: ...

    http = HTTPServer(("127.0.0.1", 0), Contesta)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    s.url = f"http://127.0.0.1:{http.server_port}"
    yield s
    http.shutdown()


def test_el_menu_dice_si_esta_en_pausa(servidor):
    assert bandeja.resumen(servidor.url) == "Servidor en marcha"
    servidor.estado["recordatorios"] = [{}]
    assert bandeja.resumen(servidor.url) == "Servidor en marcha · 1 aviso pendiente"
    servidor.estado["tareas"] = [{"proxima": 1.0}, {"proxima": None}]
    assert bandeja.resumen(servidor.url) == "Servidor en marcha · 2 avisos pendientes"
    del servidor.estado["recordatorios"], servidor.estado["tareas"]
    servidor.estado["pausa"] = {"activa": True, "motivo": "entrena FrankyCoach"}
    assert bandeja.resumen(servidor.url) == "En pausa: entrena FrankyCoach"


def test_el_texto_solo_se_manda_a_jarvis(servidor):
    assert bandeja.mandar_texto("hola ñ", servidor.url)
    assert servidor.recibido == [("/v1/jarvis/seleccion", {"texto": "hola ñ"})]
    servidor.estado = {"otro": "programa"}
    assert not bandeja.mandar_texto("secreto", servidor.url) and len(servidor.recibido) == 1


def test_si_esta_cerrado_espera_a_que_arranque(monkeypatch):
    monkeypatch.setattr(bandeja.time, "sleep", lambda _s: None)
    veces: list[str] = []
    assert bandeja.insistir("x", mandar=lambda t: veces.append(t) or len(veces) == 3) and len(veces) == 3
    assert not bandeja.insistir("x", espera_s=0, mandar=lambda _t: False)


@pytest.mark.parametrize(("texto", "en_marcha"), [("un error raro", True), ("un error raro", False), ("  \n", True)])
def test_abre_jarvis_con_lo_seleccionado(monkeypatch, texto, en_marcha):
    pasos: list[str] = []
    b = bandeja.Bandeja("", ICONO, Lanzador())
    monkeypatch.setattr(bandeja.portapapeles, "copiar_seleccion", lambda _h: texto)
    monkeypatch.setattr(bandeja, "mandar_texto", lambda t: pasos.append(f"mandado {t}") or en_marcha)
    monkeypatch.setattr(bandeja, "insistir", lambda t: pasos.append(f"insiste {t}"))
    monkeypatch.setattr(b, "abrir", lambda: pasos.append("abierta"))
    monkeypatch.setattr(b, "aviso", lambda t: pasos.append(t))
    b.texto_seleccionado()
    if not texto.strip():
        assert len(pasos) == 1 and "No veo ningún texto" in pasos[0]
    else:  # primero el texto y luego la ventana, que lo recoge al ponerse delante
        esperado = ["mandado un error raro", "abierta"] + ([] if en_marcha else ["insiste un error raro"])
        assert sorted(pasos) == sorted(esperado) and pasos[0] == esperado[0]


# --- «Jarvis» con la ventana cerrada --------------------------------------------

HIJO = """import json, sys
def di(estado, texto=""): print(json.dumps({"estado": estado, "texto": texto}), flush=True)
print("algo que no es JSON", flush=True)
di("escuchando", "ñ")
if sys.argv[1:] == ["roto"]: di("error", "sin micrófono"); sys.exit(1)
if sys.argv[1:] == ["muere"]: sys.exit(1)
sys.stdin.read()
"""


@pytest.fixture
def escucha(tmp_path, monkeypatch):
    import sys

    from jarvis_ext import app

    monkeypatch.setattr(app, "carpeta", lambda: tmp_path)
    (tmp_path / "hijo.py").write_text(HIJO, encoding="utf-8")
    vistos: list[tuple[str, str]] = []

    def crear(*args: str) -> tuple[bandeja.Escucha, list[tuple[str, str]]]:
        return bandeja.Escucha(lambda *x: vistos.append(x), [sys.executable, str(tmp_path / "hijo.py"), *args]), vistos

    return crear


def esperar(que) -> None:
    limite = time.monotonic() + 10
    while not que():
        assert time.monotonic() < limite, "no ha pasado"
        time.sleep(0.02)


def test_encender_y_apagar_el_microfono(escucha):
    e, vistos = escucha()
    e.encender()
    proceso = e._proceso
    e.encender()  # dos clics: sigue habiendo uno
    assert e._proceso is proceso and e.encendida
    esperar(lambda: e.estado == "escuchando")
    e.apagar()
    assert proceso.wait(10) == 0 and not e.encendida  # se ha cerrado solo, al cerrarse su entrada
    assert vistos == [("preparando", ""), ("escuchando", "ñ"), ("", "")]


@pytest.mark.parametrize(("como", "texto"), [("roto", "sin micrófono"), ("muere", "He dejado de escuchar. Mira escucha.log.")])
def test_si_deja_de_escuchar_lo_dice(escucha, como, texto):
    e, vistos = escucha(como)
    e.encender()
    esperar(lambda: not e.encendida)
    esperar(lambda: vistos[-1] == ("error", texto))
    assert e.estado == ""


@pytest.fixture
def con_menu(monkeypatch):
    """Una bandeja sin icono: `b.pasos` es lo que hace."""
    b = bandeja.Bandeja("", ICONO, Lanzador())
    b.pasos, b.hwnd = [], 77
    b.u = type("U", (), {"PostMessageW": lambda _s, h, m, *_: b.pasos.append((h, m))})()
    monkeypatch.setattr(b, "_icono", lambda _q: None)
    monkeypatch.setattr(b, "aviso", lambda t, *_: b.pasos.append(t))
    return b


def test_lo_que_cuenta_el_microfono(con_menu):
    b = con_menu
    b._voz("escuchando", "")
    b._voz("pausa", "entrena")
    b._voz("escuchando", "nube/voz")
    assert len(b.pasos) == 1 and "clic derecho" in b.pasos[0] and "nube" not in b.pasos[0]  # una vez, no cada noche
    b._voz("permiso", "")
    assert b.pasos[1:] == [(77, bandeja.WM_ABRIR)] and b.escucha.estado == "escuchando"
    b._voz("error", "sin micrófono")
    assert b.pasos[-1] == "sin micrófono"


def test_avisa_de_que_contesta_la_nube(con_menu):
    con_menu._voz("escuchando", "nube/voz")
    assert "en la nube" in con_menu.pasos[0]


@pytest.mark.parametrize("falla", [False, True])
def test_cerrar_del_todo(con_menu, monkeypatch, falla):
    from jarvis_ext import inicio

    b = con_menu

    def parar() -> str:
        b.pasos.append("servidor")
        if falla:
            raise inicio.ErrorInicio("no es de JARVIS")
        return "parado"

    monkeypatch.setattr(bandeja, "buscar_ventana", lambda: 55)
    monkeypatch.setattr(inicio, "parar", parar)
    monkeypatch.setattr(b.escucha, "apagar", lambda: b.pasos.append("micro"))
    b.cerrar_todo()
    esperar(lambda: len(b.pasos) == 4)
    assert b.pasos[:3] == ["micro", (55, bandeja.WM_CLOSE), "servidor"]
    # si el servidor no se puede parar, el icono se queda y lo dice
    assert b.pasos[3] == ("No se ha podido parar el servidor: no es de JARVIS" if falla else (77, bandeja.WM_CLOSE))


def test_de_fabrica_no_escucha():
    assert config.cargar().bandeja.escuchar is False and not bandeja.Bandeja("", ICONO, Lanzador()).escucha.encendida
