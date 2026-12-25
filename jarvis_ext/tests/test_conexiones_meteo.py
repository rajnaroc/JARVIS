"""El tiempo: qué se dice y de qué días. Ningún test sale a Internet."""

from __future__ import annotations

import datetime as dt

import httpx
import pytest

from jarvis_ext.conexiones import meteo
from jarvis_ext.conexiones.fuentes import ErrorConexion

HOY = dt.date(2026, 12, 25)  # viernes
DATOS = {
    "current": {"time": "2026-12-25T18:30", "temperature_2m": 7.4, "apparent_temperature": 3.1, "weather_code": 3, "wind_speed_10m": 31.2},
    "daily": {
        "time": [str(HOY + dt.timedelta(days=i)) for i in range(8)],
        "weather_code": [61, 0, 2, 71, 95, 3, 3, 777],
        "temperature_2m_max": [9.6, 12.2, 11, 4, 8, 9, 9, 9], "temperature_2m_min": [3.4, -0.6, 2, -3, 1, 2, 2, 2],
        "precipitation_probability_max": [85, 0, 4, 60, 100, 10, None, 20], "wind_speed_10m_max": [48.7, 10, 12, 20, 60, 12, None, 10],
    },
}


@pytest.fixture(autouse=True)
def sin_nada_guardado():
    meteo._guardado.clear()


def dias(cuando):
    return [str(d)[8:] for d in meteo.que_dias(cuando, HOY)]


@pytest.mark.parametrize("cuando, son", [
    ("", ["25"]), ("hoy", ["25"]), ("esta mañana", ["25"]), ("mañana", ["26"]), ("mañana por la mañana", ["26"]), ("pasado mañana", ["27"]),
    ("el sábado", ["26"]), ("el viernes", ["25"]), ("el jueves", ["31"]), ("este fin de semana", ["26", "27"]), ("esta semana", ["25", "26", "27", "28", "29", "30", "31"]),
    ("2026-12-28", ["28"]), ("no sé", ["25"]),
])
def test_que_dias(cuando, son):
    assert dias(cuando) == son


def test_el_fin_de_semana_en_domingo():
    assert meteo.que_dias("el finde", dt.date(2026, 12, 27)) == [dt.date(2026, 12, 27)]


def test_hoy():
    assert meteo.contar("Vigo", DATOS, [HOY]) == (
        "En Vigo ahora hay 7 grados (sensación de 3), nublado y viento de 31 kilómetros por hora. "
        "Hoy, entre 3 y 10 grados, lluvia débil, 85 % de probabilidad de lluvia, viento de hasta 49 kilómetros por hora.")


def test_otro_dia_y_varios():
    assert meteo.contar("Vigo", DATOS, meteo.que_dias("mañana", HOY)) == "En Vigo, mañana, entre -1 y 12 grados, despejado, sin lluvia."
    assert meteo.contar("Vigo", DATOS, meteo.que_dias("fin de semana", HOY)).split("\n") == [
        "En Vigo:", "- Mañana, entre -1 y 12 grados, despejado, sin lluvia.", "- El domingo 27, entre 2 y 11 grados, nubes y claros, sin lluvia."]
    assert "el viernes 1 de enero, entre 2 y 9 grados, cielo variable" in meteo.contar("Vigo", DATOS, [dt.date(2027, 1, 1)])
    assert "lluvia" not in meteo.contar("Vigo", DATOS, [dt.date(2026, 12, 31)])  # si no se sabe, no se dice


def test_lo_que_no_se_sabe_se_dice():
    with pytest.raises(ErrorConexion, match="hoy a dentro de 7 días"):
        meteo.contar("Vigo", DATOS, [dt.date(2027, 3, 1)])
    with pytest.raises(ErrorConexion, match="no se entiende"):
        meteo.contar("Vigo", {"error": True}, [HOY])


def test_pregunta_una_vez_cada_rato(monkeypatch):
    pedido = []

    def get(url, params=None, timeout=None):
        pedido.append((url, params))
        return httpx.Response(200, json=DATOS, request=httpx.Request("GET", url))

    monkeypatch.setattr(meteo.httpx, "get", get)
    assert meteo.prevision(42.233, -8.723) is meteo.prevision(42.233, -8.723) and len(pedido) == 1
    assert pedido[0][0] == meteo.PREVISION and pedido[0][1]["latitude"] == 42.233
    monkeypatch.setattr(meteo, "VALE_S", 0.0)
    meteo.prevision(42.233, -8.723)
    assert len(pedido) == 2


def test_busca_sitios(monkeypatch):
    def get(url, params, timeout=None):
        r = {"results": [{"name": "Vigo", "admin1": "Galicia", "country": "España", "latitude": 42.23282, "longitude": -8.72264},
                         {"name": "Madrid", "admin1": "Madrid", "country": "España", "latitude": 40.4, "longitude": -3.7}, {"name": "Roma", "latitude": 41.9, "longitude": 12.5}]}
        return httpx.Response(200, json=r if params["name"] == "Vigo" else {"generationtime_ms": 1}, request=httpx.Request("GET", url))

    monkeypatch.setattr(meteo.httpx, "get", get)
    assert meteo.buscar(" Vigo ") == [{"nombre": "Vigo", "zona": "Galicia, España", "lat": 42.233, "lon": -8.723},
                                      {"nombre": "Madrid", "zona": "España", "lat": 40.4, "lon": -3.7}, {"nombre": "Roma", "zona": "", "lat": 41.9, "lon": 12.5}]
    assert meteo.buscar("Xyzzy") == [] and meteo.buscar("a") == []


def test_sin_internet(monkeypatch):
    def nadie(*_, **__):
        raise httpx.ConnectError("api.open-meteo.com")
    monkeypatch.setattr(meteo.httpx, "get", nadie)
    with pytest.raises(ErrorConexion, match="conexión a Internet"):
        meteo.prevision(1.0, 2.0)
