"""Entiende cuándo, dicho en español: «en 10 minutos», «mañana a las seis y media de la tarde», «todos los lunes a las 9».

Solo lo que no admite dudas. Si una hora puede ser de la mañana o de la tarde («a las 6»), es la primera que llegue; y quien
lo use tiene que contestar con la fecha entera (`decir`), para que se note si no era esa.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from dataclasses import dataclass

NUMEROS = {n: i for i, n in enumerate(
    "cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciseis diecisiete dieciocho "
    "diecinueve veinte veintiuno veintidos veintitres veinticuatro veinticinco veintiseis veintisiete veintiocho "
    "veintinueve treinta".split())} | {"un": 1, "una": 1, "treinta y cinco": 35, "cuarenta": 40, "cuarenta y cinco": 45,
                                      "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90, "cien": 100}
SEMANA = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre",
         "diciembre")
SIN_HORA = {"manana": 9, "tarde": 17, "noche": 21}  # «recuérdame mañana…», «esta noche…»

N = r"(?:\d{1,3}(?!\d)|(?:" + "|".join(sorted(NUMEROS, key=len, reverse=True)) + r")\b)"
_PARTE = r"(?:(?:de|por|en) la (?P<parte>manana|tarde|noche|madrugada)|de(?:l| el) (?P<medio>mediodia))"
_DIAS = "|".join(SEMANA)


def _re(patron: str) -> re.Pattern[str]:
    return re.compile(patron.replace(" ?", r"\s*").replace(" ", r"\s+"))


_DURACION = _re(
    rf"(?:(?P<h>{N}) ?(?:horas?|h)\b(?: y (?:(?P<hmedia>media)|(?P<hcuarto>cuarto)|(?P<hm>{N})(?: ?(?:minutos?|min))?\b))?"
    rf"|(?P<m>{N}) ?(?:minutos?|min)\b|(?P<s>{N}) ?(?:segundos?|seg)\b|(?P<d>{N}) dias?\b"
    r"|(?P<fija>media hora|hora y media|(?:un )?cuarto de hora|tres cuartos de hora|un par de minutos|un par de horas)\b)")
_FIJAS = {"media hora": 1800, "hora y media": 5400, "cuarto de hora": 900, "un cuarto de hora": 900,
          "tres cuartos de hora": 2700, "un par de minutos": 120, "un par de horas": 7200}
_EN = _re(r"(?:en|dentro de|de aqui a) ")
_CADA = _re(rf"cada (?P<n>{N} )?(?P<u>minutos?|min|horas?|media hora)\b")
_REPITE = _re(rf"(?:(?P<diario>todos los dias|cada dia|a diario|diariamente)|(?P<laborables>de lunes a viernes)"
              rf"|(?:todos los|cada|los) (?P<dias>(?:{_DIAS})(?:(?: |, | y )(?:{_DIAS}))*))\b")
_HORA = _re(rf"(?:(?:a|para|sobre) las? (?P<hora>{N})(?: ?h\b)?(?:[: ](?P<min>[0-5]\d)\b| y (?P<y>media|cuarto|{N})"
            rf"| menos (?P<menos>cuarto|{N}))?(?: horas\b)?(?: en punto)?(?: {_PARTE})?"
            r"|(?:a|al) (?P<punto>mediodia|medianoche))\b")
_DIA = _re(rf"(?:para )?(?:(?P<hoy>hoy)|esta (?P<esta>manana|tarde|noche)|(?P<pasado>pasado manana)|(?P<manana>manana)"
           rf"|(?:el |este )?(?:proximo )?(?P<semana>{_DIAS})(?: que viene| proximo)?"
           rf"|el (?:dia )?(?P<num>\d{{1,2}})(?: de (?P<mes>{'|'.join(MESES)}))?)\b(?: por la (?P<parte>manana|tarde|noche)\b)?")


@dataclass(frozen=True, slots=True)
class Cuando:
    tipo: str  # una_vez | cron | interval, como en automatizacion.py
    valor: str
    fin: int = 0  # dónde acaba en el texto leído


def sombra(texto: str) -> str:
    """El texto en minúsculas, sin tildes ni signos, con las mismas letras de largo: lo que se encuentra aquí está igual allí."""
    def letra(c: str) -> str:
        base = unicodedata.normalize("NFD", c)[0].lower()
        return base if len(base) == 1 and (base.isalnum() or base in ":%") else " "

    return "".join(letra(c) for c in texto)


def numero(texto: str) -> int:
    texto = " ".join(texto.split())
    return NUMEROS[texto] if texto in NUMEROS else int(texto)


def _duracion(m: re.Match[str]) -> int:
    g = m.groupdict()
    if g["fija"]:
        return _FIJAS[" ".join(g["fija"].split())]
    if g["h"]:
        minutos = 30 if g["hmedia"] else 15 if g["hcuarto"] else numero(g["hm"]) if g["hm"] else 0
        return numero(g["h"]) * 3600 + minutos * 60
    return numero(g["m"]) * 60 if g["m"] else numero(g["s"]) if g["s"] else numero(g["d"]) * 86400


def _dia(m: re.Match[str], ahora: dt.datetime) -> dt.date | None:
    g, hoy = m.groupdict(), ahora.date()
    if g["hoy"] or g["esta"]:
        return hoy
    if g["pasado"] or g["manana"]:
        return hoy + dt.timedelta(days=2 if g["pasado"] else 1)
    if g["semana"]:  # el mismo día de la semana que hoy es el de la que viene
        return hoy + dt.timedelta(days=(SEMANA.index(g["semana"]) - hoy.weekday() - 1) % 7 + 1)
    mes = MESES.index(g["mes"]) + 1 if g["mes"] else None
    for suma in range(13):  # el próximo que haya con ese número (y ese mes)
        ano, m0 = divmod(hoy.year * 12 + hoy.month - 1 + suma, 12)
        try:
            d = dt.date(ano, m0 + 1, int(g["num"]))
        except ValueError:
            continue
        if d > hoy and mes in (None, d.month):
            return d
    return None


def _horas(m: re.Match[str]) -> tuple[int, int, str] | None:
    """(hora, minuto, parte del día o «» si no se dice)."""
    g = m.groupdict()
    if g["punto"]:
        return (12, 0, "fija") if g["punto"] == "mediodia" else (24, 0, "fija")
    h, minuto = numero(g["hora"]), int(g["min"] or 0)
    if g["y"]:
        minuto = {"media": 30, "cuarto": 15}.get(g["y"]) or numero(g["y"])
    elif g["menos"]:
        h, minuto = h - 1, 60 - (15 if g["menos"] == "cuarto" else numero(g["menos"]))
    if not (0 <= h <= 24 and 0 <= minuto < 60):
        return None
    if h == 0 or h > 12 or g["hora"].startswith("0"):
        return h, minuto, "fija"  # «18:00», «07:30»: ya es de 24 horas
    return h, minuto, "mediodia" if g["medio"] else g["parte"] or ""


def _de_24(h: int, parte: str) -> int:
    if parte == "noche":
        return 24 if h == 12 else h + 12 if h >= 6 else h + 24  # «la 1 de la noche» ya es el día siguiente
    if parte == "tarde" or parte == "mediodia" and h < 6:
        return h % 12 + 12
    return h % 12 if parte == "madrugada" else h


def _momento(horas: tuple[int, int, str], dia: dt.date | None, ahora: dt.datetime) -> dt.datetime | None:
    h, minuto, parte = horas

    def el(d: dt.date, hora: int) -> dt.datetime:
        return dt.datetime.combine(d, dt.time()) + dt.timedelta(hours=hora, minutes=minuto)

    if parte:
        h = h if parte == "fija" else _de_24(h, parte)
        posibles = [el(dia, h)] if dia else [el(ahora.date(), h), el(ahora.date() + dt.timedelta(1), h)]
    elif dia is None or dia == ahora.date():
        posibles = [el(ahora.date(), x) for x in (h, h + 12)] + ([el(ahora.date() + dt.timedelta(1), h)] if dia is None else [])
    else:
        posibles = [el(dia, h + 12 if h < 7 else h)]
    return next((p for p in posibles if p > ahora), None)


def leer(texto: str, ahora: dt.datetime) -> Cuando | None:
    """Lee un «cuándo» al principio de `texto`, que ya es una `sombra`. None si no empieza por uno que se entienda."""
    if m := _EN.match(texto):
        if not (d := _DURACION.match(texto, m.end())):
            return None
        return Cuando("una_vez", (ahora + dt.timedelta(seconds=_duracion(d))).isoformat(timespec="seconds"), d.end())
    if m := _CADA.match(texto):
        cuantos = numero(m["n"]) if m["n"] else 1
        segundos = 1800 if m["u"].startswith("media") else cuantos * (3600 if m["u"].startswith("h") else 60)
        return Cuando("interval", str(segundos), m.end())

    def hueco(i: int) -> int:
        return i + len(texto[i:]) - len(texto[i:].lstrip())

    repite = _REPITE.match(texto)
    dia = None if repite else _DIA.match(texto)
    fin = (repite or dia).end() if repite or dia else 0  # type: ignore[union-attr]
    hora = _HORA.match(texto, hueco(fin) if fin else 0)
    if hora:
        fin = hora.end()
        if not dia and not repite:  # «a las 10 de mañana» no se dice; «a las 10 mañana» y «a las 9 todos los días», sí
            repite = _REPITE.match(texto, hueco(fin))
            dia = None if repite else _DIA.match(texto, hueco(fin))
            fin = (repite or dia).end() if repite or dia else fin  # type: ignore[union-attr]
    if repite:
        horas = _horas(hora) if hora else None
        if horas is None:
            return None
        h = horas[0] if horas[2] in ("", "fija") else _de_24(horas[0], horas[2])
        if repite["dias"]:
            dias = ",".join(str(SEMANA.index(d) + 1) for d in SEMANA if re.search(rf"\b{d}\b", repite["dias"]))
        else:
            dias = "1-5" if repite["laborables"] else "*"
        return Cuando("cron", f"{horas[1]} {h % 24} * * {dias}", fin) if h < 24 or dias == "*" else None
    if not dia and not hora:
        return None
    fecha = _dia(dia, ahora) if dia else None
    if dia and fecha is None:
        return None
    parte = (dia["parte"] or dia["esta"] or "") if dia else ""
    if hora:
        horas = _horas(hora)
        if horas and not horas[2] and parte:
            horas = (horas[0], horas[1], parte)
    else:  # solo el día: a una hora normal
        horas = None if dia and dia["hoy"] else (SIN_HORA[parte or "manana"], 0, "fija")
    momento = _momento(horas, fecha, ahora) if horas else None
    return Cuando("una_vez", momento.isoformat(timespec="seconds"), fin) if momento else None


def _nombre(dia: dt.date) -> str:
    return ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")[dia.weekday()]


def hoy(dia: dt.date | None = None) -> str:
    """«jueves, 24 de diciembre de 2026»."""
    dia = dia or dt.date.today()
    return f"{_nombre(dia)}, {dia.day} de {MESES[dia.month - 1]} de {dia.year}"


def decir(momento: dt.datetime, ahora: dt.datetime) -> str:
    """«hoy a las 18:00», «mañana a las 9:00», «el viernes 1 de enero a las 10:00»."""
    dias = (momento.date() - ahora.date()).days
    hora = f"a la{'' if momento.hour == 1 else 's'} {momento.hour}:{momento:%M}"
    if dias in (0, 1, -1):
        return f"{('hoy', 'mañana', 'ayer')[dias]} {hora}"
    ano = "" if abs(dias) < 180 else f" de {momento.year}"
    return f"el {_nombre(momento)} {momento.day} de {MESES[momento.month - 1]}{ano} {hora}"
