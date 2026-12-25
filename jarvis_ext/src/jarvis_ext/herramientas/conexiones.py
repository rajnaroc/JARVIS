"""Lo que el usuario ha conectado en la página «Conexiones»: sus documentos y chats, las noticias y el tiempo (ver jarvis_ext/conexiones/)."""

from __future__ import annotations

import datetime as dt
from collections import Counter
from typing import Any

from openjarvis.tools._stubs import ToolSpec

from jarvis_ext import tiempo
from jarvis_ext.conexiones import meteo, servicio
from jarvis_ext.conexiones.fuentes import ErrorConexion
from jarvis_ext.herramientas._base import ErrorHerramienta, Herramienta, entero

DONDE = {"documentos": ("documentos", "archivos"), "whatsapp": ("whatsapp",), "notion": ("notion",), "github": ("github",)}
SE_LLAMA = {"documentos": "documentos", "whatsapp": "chats de WhatsApp", "notion": "páginas de Notion", "github": "avisos de GitHub"}
QUE_ES = {"documentos": "documento", "archivos": "documento", "whatsapp": "chat de WhatsApp", "notion": "página de Notion", "github": "aviso de GitHub"}


class BuscarEnLoMio(Herramienta):
    tool_id = "buscar_en_lo_mio"
    parametros = {
        "texto": {"type": "string", "description": "Palabras clave. Vacío: lo más reciente"},
        "donde": {"type": "string", "enum": ["todo", *DONDE], "description": "Dónde (todo)"},
        "dias": {"type": "integer", "description": "Opcional: solo los últimos N días"},
    }

    @property
    def spec(self) -> ToolSpec:
        """Con lo que hay conectado: si no, el modelo busca en Internet hasta cuándo dura tu garantía."""
        s, tiene = super().spec, donde_mirar()
        s.description = (
            f"Busca en lo que el usuario tiene guardado aquí: sus {', sus '.join(tiene)}. Úsala lo primero cuando pregunte por algo suyo que pueda estar "
            "escrito ahí, aunque no diga dónde: su garantía, su factura, su seguro, una cita, lo que le ha dicho alguien. No le pidas datos ni busques "
            "sus cosas en Internet sin haber mirado aquí."
        ) if tiene else (
            "Busca en los documentos, los chats de WhatsApp, el Notion y los avisos de GitHub del usuario. Ahora no hay nada conectado: lo hace él en la "
            "página «Conexiones»."
        )
        return s

    def hacer(self, texto: Any = "", donde: Any = "todo", dias: Any = 0) -> str:
        c, hay = servicio.actuales(), servicio.actuales().conectadas()
        pedidos = [k for k in DONDE if k in str(donde).casefold()] or list(DONDE)
        mirar = [k for k in pedidos if any(f in hay for f in DONDE[k])]
        if not mirar:
            raise ErrorHerramienta(f"El usuario todavía no ha conectado sus {' ni sus '.join(SE_LLAMA[k] for k in pedidos)}. Lo hace en la página «Conexiones»")
        encontrados = c.buscar(str(texto or ""), [f for k in mirar for f in DONDE[k]], dias=entero(dias, 0, 0, 3650))
        sitios = ", ".join(SE_LLAMA[k] for k in mirar)
        pegas = "".join(f"\n(Puede faltar algo de {id_}: {por_que})" for id_, por_que in c.problemas(mirar).items())
        if not encontrados:
            return f"Nada coincide con «{texto}». Se ha buscado en sus {sitios}. Prueba con otras palabras.{pegas}"
        partes = []
        for i, r in enumerate(encontrados, 1):
            datos = [QUE_ES[r["source"]], format(r["cuando"], "%d/%m/%Y"), r["url"]]
            partes.append(f"{i}. {r['title']} ({', '.join(d for d in datos if d)}):\n{r['content']}")
        return "\n\n".join(partes) + pegas


def donde_mirar() -> list[str]:
    """Lo que tiene conectado, para buscar ahí."""
    hay = servicio.actuales().conectadas()
    return [SE_LLAMA[k] for k in DONDE if any(f in hay for f in DONDE[k])]


class VerNoticias(Herramienta):
    tool_id = "ver_noticias"
    descripcion = (
        "Últimas noticias de los periódicos y webs que sigue el usuario, con su enlace. Úsala cuando pregunte qué noticias hay o qué se sabe de un "
        "tema de actualidad. Si no sale lo que busca, usa web_search."
    )
    parametros = {
        "texto": {"type": "string", "description": "Opcional: tema, o nombre del medio. Vacío: lo último de todos"},
        "dias": {"type": "integer", "description": "Solo los últimos N días, de 1 a 30 (2)"},
        "breve": {"type": "boolean", "description": "Solo los titulares"},
    }

    def hacer(self, texto: Any = "", dias: Any = None, breve: Any = False) -> str:
        c, tema = servicio.actuales(), str(texto or "").strip()
        if "noticias" not in c.ajustes():
            raise ErrorHerramienta("El usuario no ha elegido qué medios seguir: se hace en la página «Conexiones». Mientras tanto, busca con web_search")
        breve = breve is True or str(breve).casefold() in ("true", "1", "si", "sí")
        de_cada_uno = 3 if tema else 1 if breve else 2  # que no salgan todas del que más publica
        veces: Counter[str] = Counter()
        elegidas = []
        # Sin tema se miran todas: con un tope, los medios que publican poco no saldrían nunca.
        for n in c.buscar(tema, ("noticias",), dias=entero(dias, 7 if tema else 2, 1, 30), maximo=60 if tema else 1000):
            veces[n["author"]] += 1
            if veces[n["author"]] <= de_cada_uno:
                elegidas.append(n)
        if not elegidas:
            pegas = "".join(f" ({p})" for p in c.problemas(["noticias"]).values())
            raise ErrorHerramienta(f"Sus medios no traen nada{f' de «{tema}»' if tema else ''} estos días{pegas}. Puedes buscar con web_search")
        if breve:
            return "\n".join([f"Sobre {tema}:" if tema else "Lo último en tus medios:", *(f"- {n['author']}: {_enlace(n)}." for n in elegidas[:6])])
        ahora = dt.datetime.now().astimezone()
        return "\n".join(f"- {n['author']}, {tiempo.decir(n['cuando'], ahora)}: {_enlace(n)}"
                         + (f". {n['content']}" if n["content"] != n["title"] else "") for n in elegidas[:12])


def _enlace(n: dict[str, Any]) -> str:
    titulo = n["title"].replace("[", "(").replace("]", ")").rstrip(".")
    return f"[{titulo}]({n['url'].replace('(', '%28').replace(')', '%29')})" if n["url"] else titulo


class VerTiempo(Herramienta):
    tool_id = "ver_tiempo"
    descripcion = "El tiempo que hace ahora y la previsión de hasta 7 días: temperatura, lluvia y viento. Sin lugar, el de la ciudad del usuario."
    parametros = {
        "lugar": {"type": "string", "description": "Opcional: ciudad, y país si hay varias. Vacío: la del usuario"},
        "cuando": {"type": "string", "description": "hoy, mañana, un día de la semana, fin de semana, semana o AAAA-MM-DD (hoy)"},
    }

    def hacer(self, lugar: Any = "", cuando: Any = "hoy") -> str:
        try:
            nombre, lat, lon = self._sitio(" ".join(str(lugar or "").split())[:80])
            return meteo.contar(nombre, meteo.prevision(lat, lon), meteo.que_dias(str(cuando or "hoy"), dt.date.today()))
        except ErrorConexion as exc:
            raise ErrorHerramienta(str(exc)) from None

    @staticmethod
    def _sitio(lugar: str) -> tuple[str, float, float]:
        suyos = servicio.actuales().ajustes().get("tiempo", {}).get("lugares", [])
        pedido = tiempo.sombra(lugar).strip()
        if not pedido or pedido in ("aqui", "mi ciudad", "casa", "mi casa"):
            if not suyos:
                raise ErrorHerramienta("No sé de qué ciudad. Dímela, o guárdala en la página «Conexiones» y no te lo pregunto más")
            return suyos[0]["nombre"], suyos[0]["lat"], suyos[0]["lon"]
        for s in suyos:
            if tiempo.sombra(s["nombre"]).strip() == pedido:
                return s["nombre"], s["lat"], s["lon"]
        solo, _, zona = lugar.partition(",")  # «Valencia, Venezuela»
        hay = meteo.buscar(solo)
        if not hay:
            raise ErrorHerramienta(f"No encuentro ningún sitio que se llame «{lugar}»")
        s = next((x for x in hay if zona.strip() and tiempo.sombra(zona).strip() in tiempo.sombra(x["zona"])), hay[0])
        return f"{s['nombre']} ({s['zona']})" if s["zona"] else s["nombre"], s["lat"], s["lon"]


HERRAMIENTAS = (BuscarEnLoMio, VerNoticias, VerTiempo)
