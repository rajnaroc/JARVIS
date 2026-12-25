"""Cuándo, dicho en español."""

from __future__ import annotations

import datetime as dt

import pytest

from jarvis_ext import tiempo

AHORA = dt.datetime(2026, 12, 24, 15, 20)  # jueves


def leer(texto: str, ahora: dt.datetime = AHORA):
    s = tiempo.sombra(texto)
    c = tiempo.leer(s, ahora)
    return None if c is None else (c.valor if c.tipo != "una_vez" else c.valor[:16], texto[c.fin:].strip())


@pytest.mark.parametrize(("texto", "cuando"), [
    ("en 10 minutos", "2026-12-24T15:30"), ("en diez min", "2026-12-24T15:30"), ("dentro de media hora", "2026-12-24T15:50"),
    ("en una hora", "2026-12-24T16:20"), ("en una hora y media", "2026-12-24T16:50"), ("en hora y media", "2026-12-24T16:50"),
    ("en 2 horas y cuarto", "2026-12-24T17:35"), ("en un cuarto de hora", "2026-12-24T15:35"), ("en 2h", "2026-12-24T17:20"),
    ("en 1 hora y 20 minutos", "2026-12-24T16:40"), ("dentro de tres días", "2026-12-27T15:20"),
    ("a las 18:00", "2026-12-24T18:00"), ("a las 18.30", "2026-12-24T18:30"), ("a las 18h", "2026-12-24T18:00"),
    ("a las 6", "2026-12-24T18:00"), ("a las 3", "2026-12-25T03:00"), ("a las 4 y media", "2026-12-24T16:30"),
    ("a las seis menos cuarto", "2026-12-24T17:45"), ("a la una", "2026-12-25T01:00"), ("a las 12", "2026-12-25T00:00"),
    ("a las 7 de la mañana", "2026-12-25T07:00"), ("a las 9 de la noche", "2026-12-24T21:00"),
    ("a las 12 de la noche", "2026-12-25T00:00"), ("a las 07:30", "2026-12-25T07:30"), ("a mediodía", "2026-12-25T12:00"),
    ("mañana a las 10", "2026-12-25T10:00"), ("mañana a las 5", "2026-12-25T17:00"), ("a las 10 mañana", "2026-12-25T10:00"),
    ("mañana por la mañana a las 9 y cuarto", "2026-12-25T09:15"), ("mañana", "2026-12-25T09:00"),
    ("mañana por la tarde", "2026-12-25T17:00"), ("pasado mañana a las 8 de la tarde", "2026-12-26T20:00"),
    ("esta noche", "2026-12-24T21:00"), ("esta tarde a las 7", "2026-12-24T19:00"), ("hoy a las 8", "2026-12-24T20:00"),
    ("el viernes a las 10", "2026-12-25T10:00"), ("el jueves a las 10", "2026-12-31T10:00"), ("el lunes que viene", "2026-12-28T09:00"),
    ("el 3 de enero a las 11", "2027-01-03T11:00"), ("el día 31 a las 23:00", "2026-12-31T23:00"),
    ("todos los días a las 9", "0 9 * * *"), ("a las 9 todos los días", "0 9 * * *"), ("de lunes a viernes a las 7:30", "30 7 * * 1-5"),
    ("todos los lunes y miércoles a las 8 de la tarde", "0 20 * * 1,3"), ("cada domingo a las 12", "0 12 * * 7"),
    ("cada 2 horas", "7200"), ("cada media hora", "1800"), ("cada hora", "3600"),
])
def test_se_entiende(texto, cuando) -> None:
    assert leer(texto) == (cuando, "")


@pytest.mark.parametrize(("texto", "resto"), [
    ("mañana a las 10 que llame al dentista", "que llame al dentista"), ("en 10 minutos sacar la pizza", "sacar la pizza"),
    ("a las 6 de la tarde lo de Ana", "lo de Ana"), ("en una hora y saca la ropa", "y saca la ropa"),
    ("el viernes la reunión", "la reunión"),
])
def test_dice_donde_acaba(texto, resto) -> None:
    assert leer(texto)[1] == resto


@pytest.mark.parametrize("texto", [
    "luego", "cuando llegue a casa", "en casa", "en breve", "a las tantas", "a las 25", "hoy", "hoy a las 2", "todos los días",
    "esta mañana", "el 45 de enero", "a las 10 y 75", "", "manzanas",
])
def test_si_no_esta_claro_no_se_inventa(texto) -> None:
    assert leer(texto) is None


@pytest.mark.parametrize(("ahora", "texto", "cuando"), [
    ((2026, 12, 24, 23, 10), "a las 7", "2026-12-25T07:00"), ((2026, 12, 24, 23, 10), "a las 12", "2026-12-25T00:00"),
    ((2026, 12, 24, 9, 0), "a las 12", "2026-12-24T12:00"), ((2026, 12, 31, 20, 0), "mañana", "2027-01-01T09:00"),
    ((2027, 2, 1, 9, 0), "el 30 a las 10", "2027-03-30T10:00"),
])
def test_segun_la_hora_que_sea(ahora, texto, cuando) -> None:
    assert leer(texto, dt.datetime(*ahora))[0] == cuando


def test_decir() -> None:
    d = dt.datetime
    assert tiempo.decir(d(2026, 12, 24, 18), AHORA) == "hoy a las 18:00"
    assert tiempo.decir(d(2026, 12, 25, 1, 5), AHORA) == "mañana a la 1:05"
    assert tiempo.decir(d(2027, 1, 1, 10), AHORA) == "el viernes 1 de enero a las 10:00"
    assert tiempo.decir(d(2027, 12, 1, 10), AHORA) == "el miércoles 1 de diciembre de 2027 a las 10:00"


def test_la_sombra_mide_lo_mismo() -> None:
    for texto in ("¡Mañana, a las 6:30!", "Ñandú — «straße» İ ﬁ 😀", "é" + "e\u0301"):
        assert len(tiempo.sombra(texto)) == len(texto)
