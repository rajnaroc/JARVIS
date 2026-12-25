"""Lo último antes de entregar: que no diga que ha hecho lo que no ha hecho ni dé un total sacado de la cabeza.

Un modelo pequeño contesta «he guardado un Excel» sin guardarlo, y suma mal. Aquí se compara lo que dice con lo que ha hecho de verdad.
Primero se le devuelve para que lo arregle (`pega`). Si aun así insiste, la respuesta lleva una nota (`nota`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from jarvis_ext.agentes import documentos
from jarvis_ext.agentes.herramientas import Puesto

_HE = r"\b(?:he|hemos|se ha|se han)\b[^.\n]{0,25}?\b"
# Sin «de» por medio: «he preparado un resumen del documento» no habla de guardar nada.
_ARCHIVO = r"(?:(?!\bdel?\b)[^.\n]){0,60}?(?:\b(?:archivo|fichero|documento|excel|word|pdf|csv|hoja de cálculo)\b|\.(?:xlsx|docx|pdf|csv|html|md|txt)\b)"
# Lo que dice, con qué herramientas sería verdad y cómo se cuenta que no lo es.
DICHOS = tuple((re.compile(p, re.IGNORECASE), frozenset(con), falta) for p, con, falta in (
    (rf"{_HE}guardad[oa]s?\b|\b(?:ha quedado|han quedado|quedan?)\b[^.\n]{{0,25}}?\bguardad[oa]s?\b|{_HE}(?:cread|generad|hech|preparad|exportad|elaborad)[oa]s?\b{_ARCHIVO}",
     ("guardar_documento", "powershell"), "no se ha guardado ningún documento"),
    (rf"{_HE}(?:(?:movid|renombrad)[oa]s?\b[^.\n]{{0,60}}?\b(?:archivo|fichero|documento|factura|foto)|(?:ordenad|organizad)[oa]s?\b[^.\n]{{0,60}}?\ben\b[^.\n]{{0,20}}?\bcarpeta)s?\b",
     ("ordenar_archivos", "powershell"), "no se ha movido ningún archivo"),
    (r"\bhe\b[^.\n]{0,25}?\b(?:(?:reservad|comprad|contratad)[oa]s?\b|(?:enviad|mandad)[oa]s?\b[^.\n]{0,60}?\b(?:correo|mensaje|e-?mail|formulario|solicitud)"
     r"|(?:borrad|eliminad)[oa]s?\b[^.\n]{0,60}?\b(?:archivo|fichero|documento|carpeta|correo)s?\b)",
     ("escribir_web", "pulsar_web", "powershell"), "no se ha enviado, comprado ni borrado nada")))
_NIEGA = re.compile(r"\b(?:no|ni|nunca|tampoco)\s+(?:(?:te|me|lo|la|los|las)\s+)*$", re.IGNORECASE)
_CIFRA = rf"(?<![\d.,]){documentos.NUMERO.pattern}(?!\d)"  # enteras: calculator contesta 79.93000000000001
_TOTAL = re.compile(rf"\btotal(?:es)?\b[^\d\n]{{0,40}}?(?:[$£€]\s?({_CIFRA})|({_CIFRA})\*{{0,2}}\s?(?:€|\$|£|euros?\b|dólares\b))", re.IGNORECASE)
_ENLACE_LOCAL = re.compile(r"!?\[([^\]\n]+)\]\((?!https?://)(?:[^()\n]|\([^()\n]*\))*\)")


def sin_hacer(texto: str, puesto: Puesto) -> list[str]:
    """Lo que da por hecho y no ha hecho en este trabajo."""
    if puesto.testigo.pedido and puesto.perfil.propia.is_dir() and any(f.name in texto for f in puesto.perfil.propia.iterdir()):
        texto = ""  # le preguntas por lo que guardó otro día
    return [falta for patron, con, falta in DICHOS if not con & puesto.hechas and any(not _NIEGA.search(texto[:m.start()]) for m in patron.finditer(texto))]


def totales_sueltos(texto: str, leido: Iterable[str]) -> list[str]:
    """Los totales en dinero que no salen de nada de lo que ha leído o calculado."""
    totales = [m[1] or m[2] for m in _TOTAL.finditer(texto)]
    if not totales:
        return []
    vistos = {_cifra(n[0]) for x in leido for n in re.finditer(_CIFRA, x)}
    return [t for t in dict.fromkeys(totales) if _cifra(t) not in vistos]


def _cifra(texto: str) -> float:
    return round(documentos.a_numero(texto), 2)


def pega(texto: str, puesto: Puesto, leido: Iterable[str]) -> str:
    """Qué tiene que arreglar antes de entregar, o vacío."""
    partes = []
    if faltan := sin_hacer(texto, puesto):
        partes.append(f"Lo que dices no es verdad: esta vez {' y '.join(faltan)}. Si hay que hacerlo, usa ahora la herramienta. Si no, dilo como es.")
    if sueltos := totales_sueltos(texto, leido):
        partes.append(f"El total {' y '.join(sueltos)} no sale de ninguna cuenta: calcúlalo con calculator.")
    return " ".join((*partes, "Después, contesta otra vez con la respuesta entera y sin mencionar este aviso.")) if partes else ""


def nota(texto: str, puesto: Puesto, leido: Iterable[str]) -> str:
    """Lo que se le añade a la respuesta si, después de decírselo, sigue igual."""
    faltan = [f"- Esta vez {x}." for x in sin_hacer(texto, puesto)]
    sueltos = [f"- El total {t} no sale de ninguna cuenta: compruébalo." for t in totales_sueltos(texto, leido)]
    return "\n".join((*faltan, *sueltos))


def pulir(texto: str, instrucciones: str) -> str:
    """Sin las frases de sus instrucciones que haya copiado ni enlaces a archivos del ordenador, que en la página no abren nada."""
    suyas = {x for linea in instrucciones.split("\n") if len(x := _lisa(linea)) > 30}
    return _ENLACE_LOCAL.sub(r"\1", "\n".join(x for x in texto.split("\n") if _lisa(x) not in suyas)).strip()


def _lisa(linea: str) -> str:
    return linea.strip(" \t-*•").casefold()
