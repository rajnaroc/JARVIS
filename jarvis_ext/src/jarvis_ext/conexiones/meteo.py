"""El tiempo, de Open-Meteo: gratis para uso personal, sin cuenta ni clave (https://open-meteo.com, datos CC BY 4.0).

La fuente de OpenJarvis pide registrarse en OpenWeather y esperar a que activen la clave. A Open-Meteo solo le llega de qué sitio se pregunta.
"""

from __future__ import annotations

import datetime as dt
import threading
import time
from typing import Any

import httpx

from jarvis_ext.conexiones.fuentes import ErrorConexion
from jarvis_ext.tiempo import MESES, SEMANA, _nombre, sombra

LUGARES = "https://geocoding-api.open-meteo.com/v1/search"
PREVISION = "https://api.open-meteo.com/v1/forecast"
ESPERA_S = 12
VALE_S = 900.0  # lo que tardan ellos en cambiarlo
DIAS = 8

# Códigos de la Organización Meteorológica Mundial que usa Open-Meteo.
CIELO = {
    0: "despejado", 1: "casi despejado", 2: "nubes y claros", 3: "nublado", 45: "niebla", 48: "niebla helada", 51: "llovizna", 53: "llovizna",
    55: "llovizna intensa", 56: "llovizna helada", 57: "llovizna helada", 61: "lluvia débil", 63: "lluvia", 65: "lluvia fuerte", 66: "lluvia helada",
    67: "lluvia helada", 71: "nieve débil", 73: "nieve", 75: "nieve fuerte", 77: "granos de nieve", 80: "chubascos débiles", 81: "chubascos",
    82: "chubascos fuertes", 85: "chubascos de nieve", 86: "chubascos de nieve", 95: "tormenta", 96: "tormenta con granizo", 99: "tormenta con granizo",
}
_guardado: dict[tuple[float, float], tuple[float, dict[str, Any]]] = {}
_candado = threading.Lock()


def _pedir(url: str, params: dict[str, Any]) -> dict[str, Any]:
    try:
        r = httpx.get(url, params=params, timeout=ESPERA_S)
        r.raise_for_status()
        return dict(r.json())
    except (httpx.HTTPError, ValueError, TypeError):
        raise ErrorConexion("No se ha podido consultar el tiempo. Comprueba la conexión a Internet") from None


def buscar(nombre: str, cuantos: int = 6) -> list[dict[str, Any]]:
    """Sitios que se llaman así, los más conocidos primero."""
    if len(nombre.strip()) < 2:
        return []
    r = _pedir(LUGARES, {"name": nombre.strip()[:80], "count": cuantos, "language": "es", "format": "json"})
    return [{"nombre": x["name"], "zona": ", ".join(dict.fromkeys(z for z in (x.get("admin1"), x.get("country")) if z and z != x["name"])),
             "lat": round(float(x["latitude"]), 3), "lon": round(float(x["longitude"]), 3)} for x in r.get("results") or []]


def prevision(lat: float, lon: float) -> dict[str, Any]:
    clave = (round(lat, 3), round(lon, 3))
    with _candado:
        momento, datos = _guardado.get(clave, (0.0, {}))
    if datos and time.monotonic() - momento < VALE_S:
        return datos
    datos = _pedir(PREVISION, {
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": DIAS,
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,wind_speed_10m_max"})
    with _candado:
        _guardado[clave] = time.monotonic(), datos
    return datos


def contar(lugar: str, datos: dict[str, Any], dias: list[dt.date]) -> str:
    """Una frase si es un día, una lista si son varios. Lo mismo se lee en pantalla que se dice en voz alta."""
    try:
        d, hoy = datos["daily"], dt.date.fromisoformat(datos["current"]["time"][:10])
        fechas = [dt.date.fromisoformat(x) for x in d["time"]]
        frases = [_dia(d, fechas.index(x), x, hoy) for x in dias if x in fechas]
        ahora = ""
        if hoy in dias:
            c = datos["current"]
            sensacion = f" (sensación de {round(c['apparent_temperature'])})" if abs(c["apparent_temperature"] - c["temperature_2m"]) >= 2 else ""
            ahora = f"ahora hay {_grados(c['temperature_2m'])}{sensacion}, {CIELO.get(c['weather_code'], 'cielo variable')}"
            if c["wind_speed_10m"] >= 25:
                ahora += f" y viento de {round(c['wind_speed_10m'])} kilómetros por hora"
    except (KeyError, TypeError, ValueError, IndexError):
        raise ErrorConexion("Ha llegado algo que no se entiende al consultar el tiempo") from None
    if not frases:
        raise ErrorConexion(f"Solo se sabe el tiempo de hoy a dentro de {DIAS - 1} días")
    if len(frases) == 1:
        return f"En {lugar} {ahora}. {frases[0]}" if ahora else f"En {lugar}, {frases[0][0].lower()}{frases[0][1:]}"
    return "\n".join([f"En {lugar} {ahora}." if ahora else f"En {lugar}:", *(f"- {f}" for f in frases)])


def _grados(t: float) -> str:
    return f"{round(t)} grado{'' if abs(round(t)) == 1 else 's'}"


def _dia(d: dict[str, Any], i: int, dia: dt.date, hoy: dt.date) -> str:
    faltan = (dia - hoy).days
    nombre = {0: "Hoy", 1: "Mañana"}.get(faltan, f"El {_nombre(dia)} {dia.day}" + (f" de {MESES[dia.month - 1]}" if dia.month != hoy.month else ""))
    frase = f"{nombre}, entre {round(d['temperature_2m_min'][i])} y {round(d['temperature_2m_max'][i])} grados, {CIELO.get(d['weather_code'][i], 'cielo variable')}"
    lluvia = d["precipitation_probability_max"][i]
    if lluvia is not None:
        frase += ", sin lluvia" if lluvia < 5 else f", {round(lluvia)} % de probabilidad de lluvia"
    if (d["wind_speed_10m_max"][i] or 0) >= 40:
        frase += f", viento de hasta {round(d['wind_speed_10m_max'][i])} kilómetros por hora"
    return frase + "."


def que_dias(cuando: str, hoy: dt.date) -> list[dt.date]:
    """«hoy», «mañana», «pasado mañana», «el sábado», «el fin de semana», «esta semana» o una fecha AAAA-MM-DD."""
    s = " ".join(sombra(cuando or "hoy").split()).replace("esta manana", "hoy")
    if "fin de semana" in s or "finde" in s:
        sabado = hoy + dt.timedelta(days=(5 - hoy.weekday()) % 7 if hoy.weekday() != 6 else 0)
        return [sabado, sabado + dt.timedelta(days=1)] if sabado.weekday() == 5 else [sabado]
    if "semana" in s or "dias" in s:
        return [hoy + dt.timedelta(days=i) for i in range(DIAS - 1)]
    if "pasado manana" in s:
        return [hoy + dt.timedelta(days=2)]
    if "manana" in s.split() or "tomorrow" in s:
        return [hoy + dt.timedelta(days=1)]
    for i, nombre in enumerate(SEMANA):
        if nombre in s.split():
            return [hoy + dt.timedelta(days=(i - hoy.weekday()) % 7)]
    try:
        return [dt.date.fromisoformat(str(cuando).strip()[:10])]
    except ValueError:
        return [hoy]
