"""Órdenes que no necesitan ningún modelo: «pausa», «baja el volumen», «recuérdame en 10 minutos sacar la pizza», «¿qué tiempo hace?», «hazme una web…»

Se hacen al momento, por escrito, por voz y también de noche, con JARVIS en pausa. Solo cuentan frases enteras que no
pueden querer decir otra cosa: ante la duda, la pregunta sigue su camino y contesta el modelo. Pasan por los mismos permisos
y la misma auditoría que cuando la herramienta la pide el modelo; programar, sin preguntar antes, porque lo has escrito tú y
solo prepara un plan.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass
from typing import Any

from jarvis_ext import tiempo

NIVELES = {"maximo": 100, "la mitad": 50}
_N = rf"(?P<n>{tiempo.N}|" + "|".join(NIVELES) + r")(?: ?%| por ciento)?"
_COSA = r"(?:la |el |esta |este |lo )?(?:musica|cancion|tema|pista|video|reproduccion|spotify|youtube|que suena)"
_PISTA = r"(?: (?:cancion|tema|pista|video))?"
_VOL = r"(?:el )?(?:volumen|sonido)(?: del? (?:ordenador|pc))?"

# (frase entera, herramienta, argumentos)
_FRASES: tuple[tuple[re.Pattern[str], str, dict[str, Any]], ...] = tuple(
    (re.compile(patron), herramienta, args) for patron, herramienta, args in (
        (rf"(?:pausa|para|deten|quita) {_COSA}|pon(?:lo|la|me)? {_COSA} en pausa|ponl[oa] en pausa", "musica", {"accion": "pausar"}),
        (rf"(?:sigue|continua|reanuda|vuelve)(?: con| a poner)? {_COSA}|quita la pausa|(?:dale al )?play", "musica", {"accion": "seguir"}),
        (rf"(?:pasa a |pon |ponme )?(?:la |el )?(?:siguiente|proxima|proximo) (?:cancion|tema|pista|video)|(?:pasa|salta)(?: de)? {_COSA}",
         "musica", {"accion": "siguiente"}),
        (r"(?:vuelve a |pon |ponme )?(?:la |el )?(?:cancion|tema|pista|video) anterior|(?:vuelve a |pon |ponme )(?:la |el )?anterior",
         "musica", {"accion": "anterior"}),
        (r"(?:que|cual)(?: cancion| tema| musica)?(?: es esta| es este| esta sonando| suena| estoy escuchando)(?: ahora)?"
         r"(?: cancion)?|como se llama esta? (?:cancion|tema)|quien canta(?: esto| esta cancion)?", "musica", {"accion": "ver"}),
        (rf"(?:(?:pon|sube|baja|ajusta|deja)(?:me)? {_VOL} (?:al?|en)|volumen(?: al?)?) {_N}", "volumen", {"accion": "poner"}),
        (rf"(?:sube|subeme)(?: un poco| mas)? (?:{_VOL}|la musica)(?: un poco| mas)?(?: (?:un |en )?{_N})?|mas alto|mas volumen",
         "volumen", {"accion": "subir"}),
        (rf"(?:baja|bajame)(?: un poco| mas)? (?:{_VOL}|la musica)(?: un poco| mas)?(?: (?:un |en )?{_N})?|mas bajo|menos volumen",
         "volumen", {"accion": "bajar"}),
        (rf"(?:silencia|quita|apaga|mutea) (?:{_VOL}|el ordenador|el pc)|silencialo|mutealo", "volumen", {"accion": "silenciar"}),
        (rf"(?:quita|desactiva) el silencio|(?:activa|enciende|devuelve|vuelve a poner) {_VOL}", "volumen", {"accion": "sonar"}),
        (r"(?:que|cuanto) volumen (?:hay|tiene|tengo)(?: puesto)?|a cuanto esta el volumen", "volumen", {"accion": "ver"}),
    ))
# Solas pueden ser la respuesta a otra cosa («¿pasamos al siguiente ejercicio?»): solo valen si está sonando algo.
_SI_SUENA = {"pausa": "pausar", "pausalo": "pausar", "pausala": "pausar", "siguiente": "siguiente", "la siguiente": "siguiente",
             "pasala": "siguiente", "anterior": "anterior", "la anterior": "anterior"}


_RECORDAR = re.compile(r"(?:(?:recuerda|recordar|avisa|avisar|acuerda)me|me (?:recuerdas|avisas)"
                       r"|(?:pon|ponme|crea|creame|programa|anade|hazme)(?: un)? (?P<cosa>recordatorio|aviso))\b".replace(" ", r"\s+"))
_TEMPORIZADOR = re.compile(rf"(?:pon|ponme|programa|inicia|empieza)(?: un)? temporizador(?: de| para| en)? (?P<rato>{tiempo.N}.*)"
                           .replace(" ", r"\s+"))
_ENLACE = re.compile(r"(?:(?:de\s+)?que|de|para|es)\b\s*")
# «avísame si…», «recuérdame lo que…», «recuérdame cómo…»: no es un texto para una hora
_NO_ES = re.compile(r"(?:(?:de\s+)?(?:si|lo\s+que|cuando|como|quien(?:es)?|cual(?:es)?|donde|cuant[oa]s?|por\s+que))\b")
_HORA = re.compile(r"(?:que hora es|dime la hora|(?:me dices|tienes) la hora)(?: ya| ahora)?")
_DIA = re.compile(r"(?:que dia(?: de la semana)? es|a que dia estamos|(?:que|cual es la) fecha(?: es)?|en que fecha estamos)(?: de)?(?: hoy)?")
_LISTA = re.compile(r"(?:(?:que|cuales|cuantos) (?:recordatorios|avisos)(?: tengo| hay)?|(?:dime |lee |ensename )?mis recordatorios)"
                    r"(?: puestos| pendientes)?")

_DIA_DICHO = (r"(?:hoy|ahora(?: mismo)?|manana|pasado manana|(?:esta|por la) (?:manana|tarde|noche)|(?:toda )?esta semana|(?:este |el )?(?:fin de semana|finde)"
              r"|(?:este |el )?(?:" + "|".join(tiempo.SEMANA) + "))")
# «¿Qué tiempo hace en Vigo mañana?». Un sitio con artículo solo si es de los que lo llevan: «en el horno» no es una ciudad.
_TIEMPO = re.compile(
    (r"(?:(?:(?:dime |sabes )?(?:que|el|cual es el|como (?:esta|va a estar|viene) el) (?:tiempo|clima)(?: (?:hace|hara|va a hacer|tenemos|habra))?"
     r"|(?:que temperatura|cuantos grados|cuanto (?:frio|calor)) (?:hace|hara|va a hacer|hay)"
     r"|va a (?:llover|nevar)|llovera|llueve|nevara|nieva|(?:hace|hara|va a hacer) (?:mucho )?(?:frio|calor|viento|sol)"
     r"|(?:necesito|me llevo|cojo|me hace falta)(?: el)? paraguas)"
     rf"(?: (?:para )?(?P<antes>{_DIA_DICHO}))?"
     r"(?: en (?P<lugar>(?!(?!las palmas|la (?:coruna|rioja|laguna|palma|gomera|habana|paz)|el (?:hierro|ejido|escorial|puerto|prat)|los angeles)"
     r"(?:el|la|los|las|mi|tu|su|casa|una?)\b)[a-z][a-z\s]{1,40}?))?"
     rf"(?: (?:para )?(?P<despues>{_DIA_DICHO}))?)").replace(" ", r"\s+"))
_NOTICIAS = re.compile(
    (r"(?:(?:(?:dime|lee|leeme|ponme|cuentame|dame|ensename|hay|que|cuales son)(?: las| los)? |las |los )?(?:ultimas |ultimos |principales )?(?:noticias|titulares)"
     r"(?: (?:hay|tenemos|de hoy|del dia|hoy|de ahora|de ultima hora|nuevas|importantes))*(?: (?:de|sobre|acerca de) (?!(?:mi|mis|tu|tus|nuestr[oa]s?)\b)(?P<tema>\w[\w\s]{1,40}))?"
     r"|que (?:ha pasado|pasa|esta pasando)(?: hoy)? en el mundo(?: hoy)?)").replace(" ", r"\s+"))

# Hacer algo nuevo. «Hazme un programa de entrenamiento» o «un juego de palabras» no son esto.
_NUEVO = re.compile(
    r"(?:(?:haz|crea|programa|desarrolla|construye|monta|disena)(?:me|nos)?|quiero que (?:me |nos )?(?:hagas|crees|programes|desarrolles|disenes))"
    r" (?:una?|la|mi) (?:\w+ )?(?:(?:pagina|sitio) web|web|landing(?: page)?|tienda (?:online|en linea|virtual)|app|aplicacion(?! de (?:la|una|un) )"
    r"|videojuego|juego(?! de (?:palabras|mesa|rol|manos))|script(?! (?:de|para) (?:un|una|el|la|mi) (?:video|anuncio|podcast|corto))"
    r"|programa (?:que|en (?:python|javascript|java|c|rust|go)\b)|bot (?:de|para) (?:discord|telegram|whatsapp|twitch)"
    r"|extension (?:de|para) (?:chrome|edge|firefox|el navegador))\b.*")
_EN_PROYECTO = re.compile(r"en (?:el |mi )?proyecto (?:de )?")
_PREGUNTA = re.compile(r"\W*(?:que|como|cual(?:es)?|cuant[oa]s?|donde|cuando|por que|quien(?:es)?|hay|tiene|funciona|sabes)\b")


@dataclass(frozen=True, slots=True)
class Orden:
    herramienta: str
    argumentos: dict[str, Any]
    si_suena: bool = False


_ANTES = re.compile(r"\s*(?:(?:oye|eh|hey|vale|venga|a\s+ver|jarvis|por\s+favor|puedes|podrias)\s+)*")
_DESPUES = re.compile(r"(?:\s+(?:por\s+favor|jarvis|anda|gracias|porfa))*\s*$")


def _util(texto: str) -> tuple[str, str]:
    """El texto y su `sombra`, sin el nombre de JARVIS ni cortesías alrededor. Miden lo mismo."""
    s = tiempo.sombra(texto)
    ini = _ANTES.match(s).end()  # type: ignore[union-attr] - puede no quitar nada, pero siempre encaja
    fin = _DESPUES.search(s, ini).start()  # type: ignore[union-attr]
    return texto[ini:fin], s[ini:fin]


def interpretar(texto: str, ahora: dt.datetime | None = None) -> Orden | None:
    original, s = _util(texto)
    llano = " ".join(s.split())
    if len(texto) > 300:  # lo que se encarga programar puede llevar mucho detalle; lo demás, no
        return Orden("programar", {"pedido": original.strip()}) if _NUEVO.match(llano[:300]) else None
    for patron, herramienta, args in _FRASES:
        if m := patron.fullmatch(llano):
            n = m.groupdict().get("n")
            return Orden(herramienta, {**args, "nivel": NIVELES.get(n) or tiempo.numero(n)} if n else args)
    if llano in _SI_SUENA:
        return Orden("musica", {"accion": _SI_SUENA[llano]}, si_suena=True)
    if _HORA.fullmatch(llano) or _DIA.fullmatch(llano):
        return Orden("reloj", {"que": "hora" if "hora" in llano else "dia"})
    if _LISTA.fullmatch(llano):
        return Orden("listar_tareas", {})
    util = s.rstrip()
    if m := _TIEMPO.fullmatch(util):
        return Orden("ver_tiempo", {"lugar": _dicho(original, m, "lugar"), "cuando": _dicho(original, m, "antes") or _dicho(original, m, "despues") or "hoy"})
    if m := _NOTICIAS.fullmatch(util):
        return Orden("ver_noticias", {"texto": _dicho(original, m, "tema"), "breve": True})
    if _NUEVO.fullmatch(llano):
        return Orden("programar", {"pedido": original.strip()})
    if m := _EN_PROYECTO.match(s):
        return Orden("programar", {"proyecto": original[m.end():], "pedido": ""})
    return _recordatorio(original, s, ahora or dt.datetime.now())


def _recordatorio(original: str, s: str, ahora: dt.datetime) -> Orden | None:
    """«recuérdame [cuándo] que [qué]» o «recuérdame que [qué] [cuándo]»."""
    if m := _TEMPORIZADOR.fullmatch(s):
        rato = " ".join(original[m.start("rato"):].split())
        c = tiempo.leer(f"en {' '.join(m['rato'].split())}", ahora)
        entero = c is not None and c.fin == len(f"en {' '.join(m['rato'].split())}")
        return Orden("recordar", {"que": f"Se acabó el temporizador de {rato}", "cuando": f"en {rato}"}) if entero else None
    m = _RECORDAR.match(s)
    if m is None:
        return None
    ini = _salta(s, m.end())
    if c := tiempo.leer(s[ini:], ahora):  # primero el cuándo
        cuando, que = (ini, ini + c.fin), (ini + c.fin, len(s))
    else:  # o al final: el trozo más largo que se entienda entero
        for p in re.finditer(r"\b\w", s[ini:]):
            i = ini + p.start()
            if (c := tiempo.leer(s[i:], ahora)) and i + c.fin == len(s.rstrip()):
                cuando, que = (i, len(s)), (ini, i)
                break
        else:
            return None
    a, b = _salta(s, que[0]), que[1]
    if _NO_ES.match(s, a) or re.match(r"(?i)qué\b", original[a:b]):
        return None
    while e := _ENLACE.match(s, a, b):
        a = e.end()
    texto = original[a:b].strip(" .,;:!¡\n\t")
    if not texto:
        if s.startswith("recu") or "recuerdas" in s[:14]:
            return None  # «recuérdame a las 6»: ¿el qué? Que lo pregunte el modelo
        texto = "Me pediste que te avisara a esta hora"
    return Orden("recordar", {"que": texto[0].upper() + texto[1:], "cuando": " ".join(original[slice(*cuando)].split())})


def _dicho(original: str, m: re.Match[str], grupo: str) -> str:
    """Lo que se dijo ahí, con sus tildes. "" si no se dijo."""
    return " ".join(original[m.start(grupo):m.end(grupo)].split()) if m[grupo] else ""


def _salta(s: str, i: int) -> int:
    return i + len(s[i:]) - len(s[i:].lstrip())


def atender(texto: str) -> str | None:
    """Hace la orden y devuelve qué ha pasado. None si no es una orden corta: que conteste el modelo."""
    orden = interpretar(texto)
    if orden is None:
        return None
    if orden.herramienta == "reloj":
        ahora = dt.datetime.now()
        return (f"{'Es la' if ahora.hour == 1 else 'Son las'} {ahora.hour}:{ahora:%M}." if orden.argumentos["que"] == "hora"
                else f"Hoy es {tiempo.hoy()}.")
    if orden.herramienta == "programar":
        return _programar(**orden.argumentos)
    from openjarvis.core.types import ToolCall
    from openjarvis.tools._stubs import ToolExecutor

    from jarvis_ext import multimedia, permisos
    from jarvis_ext.herramientas.conexiones import VerNoticias, VerTiempo
    from jarvis_ext.herramientas.multimedia import Musica, Volumen
    from jarvis_ext.herramientas.tareas import ListarTareas, Recordar

    if orden.si_suena:
        try:
            if not multimedia.reproductor("ver").get("sonaba"):
                return None
        except multimedia.ErrorMultimedia:
            return None
    r = ToolExecutor([Musica(), Volumen(), Recordar(), ListarTareas(), VerTiempo(), VerNoticias()]).execute(
        ToolCall(id="orden", name=orden.herramienta, arguments=json.dumps(orden.argumentos)))
    if not r.success and (orden.herramienta == "ver_noticias" or orden.argumentos.get("lugar")):
        return None  # ese sitio no existe, o tus medios no hablan de eso: que lo mire el modelo
    return permisos.sin_marca(str(r.content))


def _programar(pedido: str, proyecto: str = "") -> str | None:
    """Empieza el plan. Nada cambia hasta que lo apruebes en la página «Programar»."""
    from jarvis_ext.programar import encargos

    taller = encargos.actual()
    if taller is None:
        return None
    nombre = ""
    if proyecto:  # «en el proyecto mi-web, pon…»: el nombre más largo que haya
        s = tiempo.sombra(proyecto)
        nombres = [p["nombre"] for p in taller.proyectos() if re.match(re.escape(tiempo.sombra(p["nombre"])) + r"\b", s)]
        if not nombres:
            return None
        nombre = max(nombres, key=len)
        pedido = proyecto[len(nombre):].strip(" ,.:;\n\t")
        if not pedido or "?" in pedido or _PREGUNTA.match(tiempo.sombra(pedido)):
            return None  # una pregunta sobre el proyecto la contesta el modelo
    try:
        e = taller.nuevo(nombre or encargos.nombre_libre(taller, pedido), pedido, crear=not nombre)
    except encargos.ErrorProgramar as exc:
        return f"No puedo empezar con eso: {exc}"
    return (f"Me pongo con el plan de «{e.proyecto}». No cambio nada hasta que lo apruebes: [míralo en Programar](/programar?encargo={e.id}).")
