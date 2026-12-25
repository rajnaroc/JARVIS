"""Recordatorios: a su hora, sin modelo, y la frase «recuérdame…»."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from jarvis_ext import automatizacion, ordenes, permisos, recordatorios
from jarvis_ext.herramientas import tareas
from jarvis_ext.permisos import Veredicto

AHORA = dt.datetime(2026, 12, 24, 15, 20)


@pytest.fixture
def e(tmp_path):
    e = SimpleNamespace(ahora=AHORA.timestamp(), avisos=[], sale=True, ruta=tmp_path / "r.db")

    def avisar(titulo, texto):
        e.avisos.append((titulo, texto))
        return e.sale

    e.abrir = lambda: recordatorios.Recordatorios(e.ruta, avisar, reloj=lambda: e.ahora)
    e.r = e.abrir()
    yield e
    e.r.cerrar()


def pasa(e, **cuanto) -> None:
    e.ahora += dt.timedelta(**cuanto).total_seconds()
    e.r.mirar()


def test_sale_a_su_hora_y_una_sola_vez(e) -> None:
    e.r.poner("Sacar la pizza", "una_vez", "2026-12-24T15:30:00")
    pasa(e, minutes=9, seconds=59)
    assert e.avisos == []
    pasa(e, seconds=1)
    pasa(e, seconds=1)
    assert e.avisos == [("Recordatorio", "Sacar la pizza")] and e.r.lista() == []


def test_con_jarvis_cerrado_sale_al_abrir_y_dice_de_cuando_era(e) -> None:
    e.r.poner("Llamar", "una_vez", "2026-12-24T18:00:00")
    e.r.cerrar()
    e.ahora += 20 * 3600
    e.r = e.abrir()
    e.r.mirar()
    assert e.avisos == [("Recordatorio de ayer a las 18:00", "Llamar")]


def test_se_repite_y_no_repasa_los_perdidos(e) -> None:
    e.r.poner("Pastilla", "cron", "0 9 * * *")
    pasa(e, hours=18)  # día 25 a las 9:20: veinte minutos tarde, sí sale
    assert e.avisos == [("Recordatorio de hoy a las 9:00", "Pastilla")]
    pasa(e, days=3)  # estuvo apagado: el último que tocaba es de hace mucho
    assert len(e.avisos) == 1
    assert dt.datetime.fromtimestamp(e.r.lista()[0]["siguiente"]) == dt.datetime(2026, 12, 29, 9)


def test_si_no_se_ha_podido_avisar_no_se_pierde(e, monkeypatch) -> None:
    monkeypatch.setattr(e.r._parar, "wait", lambda _s: False)
    e.r.poner("Importante", "una_vez", "2026-12-24T15:30:00")
    e.sale = False
    pasa(e, minutes=10)
    assert len(e.r.lista()) == 1
    e.sale = True
    pasa(e, seconds=30)
    assert len(e.avisos) == 2 and e.r.lista() == []


@pytest.mark.parametrize(("que", "tipo", "valor", "motivo"), [
    ("  ", "una_vez", "2026-12-24T18:00:00", "falta qué"), ("x", "una_vez", "2026-12-24T15:00:00", "ya ha pasado"),
    ("x", "interval", "60", "mínimo"), ("x", "cron", "* * * * *", "se repite"),
])
def test_lo_que_no_vale(e, que, tipo, valor, motivo) -> None:
    with pytest.raises(automatizacion.HorarioNoValido, match=motivo):
        e.r.poner(que, tipo, valor)
    assert e.r.lista() == []


def test_hay_un_maximo(e, monkeypatch) -> None:
    monkeypatch.setattr(recordatorios, "MAX", 2)
    for _ in range(2):
        e.r.poner("x", "una_vez", "2026-12-24T18:00:00")
    with pytest.raises(automatizacion.HorarioNoValido, match="máximo"):
        e.r.poner("x", "una_vez", "2026-12-24T18:00:00")


def test_sale_en_pausa_y_con_otra_tarea_en_marcha(tmp_path) -> None:
    """Los mira su propio hilo: ni la pausa del entreno ni una tarea larga lo retrasan."""
    import threading

    salio = threading.Event()
    r = recordatorios.Recordatorios(tmp_path / "r.db", lambda *_a: salio.set() or True)
    momento = dt.datetime.now() + dt.timedelta(seconds=1)
    r.poner("x", "una_vez", momento.isoformat())
    r.empezar()
    assert salio.wait(5)
    r.cerrar()


# --- la frase ------------------------------------------------------------------

@pytest.mark.parametrize(("texto", "que", "cuando"), [
    ("Recuérdame en 10 minutos sacar la pizza", "Sacar la pizza", "en 10 minutos"),
    ("Jarvis, recuérdame que saque la pizza dentro de 10 minutos, por favor.", "Saque la pizza", "dentro de 10 minutos"),
    ("recuérdame mañana a las 10 que llame al dentista", "Llame al dentista", "mañana a las 10"),
    ("Recuérdame llamar a mamá a las seis y media de la tarde", "Llamar a mamá", "a las seis y media de la tarde"),
    ("recuérdame mañana llamar a Íñigo", "Llamar a Íñigo", "mañana"),
    ("ponme un recordatorio para el viernes a las 9:30 de renovar el DNI", "Renovar el DNI", "para el viernes a las 9:30"),
    ("pon un recordatorio de renovar el DNI el viernes a las 9:30", "Renovar el DNI", "el viernes a las 9:30"),
    ("recuérdame todos los días a las 9 tomar la pastilla", "Tomar la pastilla", "todos los días a las 9"),
    ("recuérdame que tengo reunión a las 17:00", "Tengo reunión", "a las 17:00"),
    ("¿Me recuerdas lo de la cena a las 20:00?", "Lo de la cena", "a las 20:00"),
    ("Recuérdame a las 20:00 que a las 21:00 viene Ana", "A las 21:00 viene Ana", "a las 20:00"),
    ("avísame en media hora", "Me pediste que te avisara a esta hora", "en media hora"),
    ("ponme un temporizador de 5 minutos", "Se acabó el temporizador de 5 minutos", "en 5 minutos"),
    ("pon un temporizador de hora y media", None, None),
])
def test_recuerdame(texto, que, cuando) -> None:
    o = ordenes.interpretar(texto, AHORA)
    if que is None:
        assert o is None or o.herramienta == "recordar"
        return
    assert o is not None and o.herramienta == "recordar"
    assert (o.argumentos["que"], o.argumentos["cuando"].strip(" ,.?")) == (que, cuando)


@pytest.mark.parametrize("texto", [
    "recuérdame lo que dije a las 5", "recuérdame qué tengo mañana a las 10", "avísame si llueve mañana", "avísame cuando acabe",
    "recuérdame cómo se llamaba el del viernes", "recuérdame quién viene mañana", "recuérdame a las 6", "recuérdame llamar a mamá",
    "recuérdame que mañana tengo médico", "¿recuerdas lo de ayer a las 6?", "recuérdame sacar la basura cuando llegue a casa",
    "recuerda que me llamo Aarón", "recuérdame mañana si llueve",
])
def test_ante_la_duda_contesta_el_modelo(texto) -> None:
    assert ordenes.interpretar(texto, AHORA) is None


@pytest.mark.parametrize("texto", ["¿Qué recordatorios tengo?", "dime mis recordatorios", "¿cuántos recordatorios hay pendientes?"])
def test_pregunta_por_ellos(texto) -> None:
    assert ordenes.interpretar(texto) == ordenes.Orden("listar_tareas", {})


@pytest.fixture
def puestos(tmp_path):
    r = recordatorios.Recordatorios(tmp_path / "r.db", lambda *_a: True)
    recordatorios.instalar(r)
    yield r
    recordatorios.instalar(None)
    r.cerrar()


def test_la_frase_lo_deja_puesto_y_dice_la_hora(puestos) -> None:
    dicho = ordenes.atender("recuérdame mañana a las 10 llamar al dentista")
    assert dicho == "Recordatorio puesto para mañana a las 10:00: «Llamar al dentista»."
    r, = puestos.lista()
    manana = dt.date.today() + dt.timedelta(1)
    assert r["que"] == "Llamar al dentista" and dt.datetime.fromtimestamp(r["siguiente"]) == dt.datetime.combine(manana, dt.time(10))


@pytest.mark.parametrize("cuando", ["2030-12-31 18:00", "mañana a las 10:00", "diario 08:00", "lunes,viernes 20:30", "cada 2 horas"])
def test_formatos_del_modelo(puestos, cuando) -> None:
    r = tareas.Recordar().execute(que="Algo", cuando=cuando)
    assert r.success and len(puestos.lista()) == 1 and ("se repetirá" in r.content) == (cuando[0] in "dlc")


def test_si_no_se_entiende_no_se_pone(puestos) -> None:
    r = tareas.Recordar().execute(que="Algo", cuando="cuando puedas")
    assert not r.success and "No entiendo" in r.content and puestos.lista() == []


def test_sin_servidor_lo_dice() -> None:
    r = tareas.Recordar().execute(que="x", cuando="en 10 minutos")
    assert not r.success and "en marcha" in r.content


# --- permisos --------------------------------------------------------------------

@pytest.mark.parametrize(("privado", "webs", "veredicto"), [
    (False, None, Veredicto.PERMITIR), (True, None, Veredicto.CONFIRMAR), (False, "https://x", Veredicto.CONFIRMAR)])
def test_no_lo_puede_poner_lo_que_ha_leido(privado, webs, veredicto) -> None:
    from jarvis_ext import config

    d = permisos.Politica(config.cargar()).decidir("recordar", {"que": "x", "cuando": "y"}, leyo_privado=privado, webs=webs)
    assert d.veredicto is veredicto


def test_una_tarea_no_puede_ponerlos() -> None:
    assert "recordar" in permisos.GESTION_TAREAS


# --- el día y la hora ----------------------------------------------------------------

def test_la_hora_y_el_dia_sin_modelo() -> None:
    from jarvis_ext import tiempo

    assert ordenes.atender("Jarvis, ¿qué hora es?") in {
        f"{'Es la' if t.hour == 1 else 'Son las'} {t.hour}:{t:%M}." for t in (dt.datetime.now(), dt.datetime.now() - dt.timedelta(minutes=1))}
    assert ordenes.atender("¿Qué día es hoy?") == f"Hoy es {tiempo.hoy()}."
    assert tiempo.hoy(dt.date(2026, 12, 24)) == "jueves, 24 de diciembre de 2026"
    assert ordenes.interpretar("¿qué hora es en Tokio?") is None and ordenes.interpretar("¿qué día es la cena?") is None


def test_el_modelo_local_sabe_que_dia_es() -> None:
    from openjarvis.core.types import Message, Role

    from jarvis_ext import pausa, tiempo

    antes = [Message(role=Role.SYSTEM, content="Eres JARVIS."), Message(role=Role.USER, content="hola")]
    (mensajes,), _ = pausa._preparar((antes,), {})
    assert mensajes[0].content == f"Eres JARVIS.\n\nHoy es {tiempo.hoy()}." and antes[0].content == "Eres JARVIS."
    assert pausa._preparar((), {"messages": antes})[1]["messages"][0].content == mensajes[0].content
    solo = [Message(role=Role.USER, content="hola")]
    assert pausa._preparar((solo,), {})[0][0] == solo  # sin instrucciones no se añade nada
