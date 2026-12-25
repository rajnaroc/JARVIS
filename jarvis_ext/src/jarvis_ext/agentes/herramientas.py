"""Lo que pueden usar los agentes, además de lo que ya tiene JARVIS.

Cada una está atada al `Puesto` de quien trabaja: su perfil, su pestaña y su testigo. Aquí no se decide si se puede: politica.py.
"""

from __future__ import annotations

import json
import re
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from jarvis_ext.agentes import documentos
from jarvis_ext.agentes.navegador import Navegador, NoAbre, Pagina, Pestana, trocear
from jarvis_ext.agentes.perfil import Perfil
from jarvis_ext.ejecuciones import Testigo
from jarvis_ext.herramientas._base import ErrorHerramienta, Herramienta, entero
from jarvis_ext.permisos import describir

LARGO = {"internet": 12_000, "pc": 6_000}  # letras que se le dan de una vez
MAX_CAMBIOS = 300
_DIRECCION = re.compile(r"https?://[^\s<>\"'|\])}]+")


@dataclass
class Trabajo:
    """Lo que comparten un agente y sus ayudantes mientras dura un trabajo."""

    navegador: Navegador
    vistas: set[str] = field(default_factory=set)  # direcciones que han salido en lo que han leído
    sin_respuesta: bool = False  # caducó un permiso: no estás, y no se vuelve a esperar otra media hora
    candado: Any = field(default_factory=threading.Lock)  # para guardar de uno en uno


class Puesto:
    """Lo que tiene a mano quien trabaja. La pestaña es solo suya."""

    def __init__(self, perfil: Perfil, testigo: Testigo, trabajo: Trabajo, quien: str = "") -> None:
        self.perfil, self.testigo, self.trabajo, self.quien = perfil, testigo, trabajo, quien
        self._pestana: Pestana | None = None
        self.hechas: set[str] = set()  # las herramientas que le han funcionado
        self.apuntar(perfil.encargo)

    @property
    def pestana(self) -> Pestana:
        if self._pestana is None:
            self._pestana = self.trabajo.navegador.pestana()
        return self._pestana

    @property
    def pagina(self) -> Pagina | None:
        return self._pestana.pagina if self._pestana else None

    @property
    def sin_enviar(self) -> dict[str, str]:
        return self._pestana.escrito if self._pestana else {}

    @property
    def largo(self) -> int:
        return LARGO[self.perfil.cerebro]

    def cerrar(self) -> None:
        if self._pestana is not None:
            self._pestana.cerrar()

    def apuntar(self, texto: str) -> None:
        self.trabajo.vistas.update(_llana(u) for u in _DIRECCION.findall(texto))

    def vista(self, url: str) -> bool:
        return _llana(url) in self.trabajo.vistas

    def contar(self, nombre: str, args: dict[str, Any]) -> str:
        """Qué va a hacer esa llamada, en claro. Sale en la lista de pasos y al pedirte permiso."""
        def dato(k: str) -> str:
            return " ".join(str(args.get(k) or "").split())

        donde = urlsplit(self.pagina.url).hostname if self.pagina else ""
        if nombre == "buscar_web":
            return f"Busca «{dato('que')}»"
        if nombre == "abrir_web":
            return f"Abre {dato('url')}" + (f", parte {args['parte']}" if entero(args.get("parte"), 1, 1, 999) > 1 else "")
        if nombre == "pulsar_web":
            return f"Pulsa «{self._elemento(args.get('numero')).get('nombre') or args.get('numero')}» en {donde or 'la página'}" + (
                f" y envía {self._escrito(self.sin_enviar)}" if self.sin_enviar and self._elemento(args.get("numero")).get("tipo") == "boton" else "")
        if nombre == "escribir_web":
            campos = {str(self._elemento(n).get("nombre") or n): t for n, t in campos_de(args.get("campos"))}
            boton = entero(args.get("pulsar"), 0, 0, 9999)
            return f"Escribe en {donde or 'la página'} {self._escrito(campos)}" + (f" y pulsa «{self._elemento(boton).get('nombre') or boton}»" if boton else "")
        if nombre == "guardar_documento":
            return ("Añade a" if args.get("anadir") else "Guarda") + f" {dato('nombre')}"
        if nombre == "leer_documento":
            return f"Lee {Path(dato('ruta') or '?').name}"
        if nombre == "listar_carpeta":
            return f"Mira la carpeta {dato('ruta')}"
        if nombre == "buscar_archivos":
            return f"Busca archivos «{dato('patron')}» en {dato('carpeta')}"
        if nombre == "ordenar_archivos":
            return contar_cambios(cambios_de(args.get("cambios"), self.perfil))
        if nombre == "powershell":
            return f"Ejecuta: {args.get('orden')}"
        if nombre == "repartir":
            return f"Reparte el trabajo entre {len(args.get('tareas') or [])} ayudantes"
        if nombre == "calculator":
            return f"Calcula {dato('expression')}"
        return describir(nombre, args)

    def _elemento(self, numero: Any) -> dict[str, Any]:
        return (self.pagina.elemento(entero(numero, 0, 0, 9999)) if self.pagina else None) or {}

    @staticmethod
    def _escrito(campos: dict[str, str]) -> str:
        return ", ".join(f"{k}: «{v}»" for k, v in campos.items())


def _llana(url: str) -> str:
    """La misma dirección, se escriba como se escriba."""
    u = urlsplit(url.strip().rstrip(".,;:"))
    return f"{u.netloc.casefold().removeprefix('www.')}{u.path.rstrip('/')}" + (f"?{u.query}" if u.query else "")


def con_esquema(url: Any) -> str:
    url = str(url or "").strip().strip("<>\"'")
    return url if "://" in url or not re.match(r"[\w-]+(\.[\w-]+)+([/?#]|$)", url) else f"https://{url}"


def _lista(valor: Any) -> list[Any]:
    """Algunos modelos mandan la lista escrita dentro de un texto."""
    if isinstance(valor, str):
        try:
            valor = json.loads(valor)
        except ValueError:
            return []
    return valor if isinstance(valor, list) else [valor] if isinstance(valor, dict) else []


def campos_de(valor: Any) -> list[tuple[int, str]]:
    return [(entero(c.get("numero"), 0, 0, 9999), str(c.get("texto") if c.get("texto") is not None else "")) for c in _lista(valor) if isinstance(c, dict)]


def cambios_de(valor: Any, perfil: Perfil) -> list[tuple[str, str]]:
    return [(perfil.completar(c.get("de")), perfil.completar(c.get("a"))) for c in _lista(valor) if isinstance(c, dict)]


def contar_cambios(cambios: list[tuple[str, str]]) -> str:
    """Agrupados por carpetas, para poder revisarlos todos antes de decir que sí."""
    grupos: dict[str, list[str]] = {}
    for de, a in cambios:
        d, h = Path(de), Path(a)
        cerca = h.parent.is_relative_to(d.parent)  # dentro de la misma: basta con decir en qué parte
        queda = str(h.relative_to(d.parent)) if cerca else h.name
        grupos.setdefault(f"de {d.parent}" if cerca else f"de {d.parent} a {h.parent}", []).append(d.name if queda == d.name else f"{d.name} → {queda}")
    total = f"Mueve {len(cambios)} {'archivo' if len(cambios) == 1 else 'archivos'}"
    if len(grupos) == 1:
        (donde, nombres), = grupos.items()
        return "\n  ".join((f"{total} {donde}", *nombres))
    return "\n".join((total, *("\n  ".join((f"D{donde[1:]}:", *nombres)) for donde, nombres in grupos.items())))


class _Suya(Herramienta):
    """Una herramienta atada a quien la usa."""

    def __init__(self, puesto: Puesto) -> None:
        self.puesto = puesto


# ── Internet ──


class BuscarWeb(_Suya):
    tool_id = "buscar_web"
    descripcion = "Busca en Internet y da títulos, direcciones y resúmenes. Los resúmenes pueden estar viejos: abre después las mejores páginas con abrir_web."
    parametros = {"que": {"type": "string", "description": "Lo que buscarías tú, en pocas palabras."}}
    obligatorios = ("que",)
    espera_s = 40.0

    def hacer(self, que: Any) -> str:
        from openjarvis.tools.web_search import WebSearchTool

        if _DIRECCION.search(str(que)):  # la de OpenJarvis la abriría sin pasar por el filtro
            raise ErrorHerramienta("Para abrir una dirección usa abrir_web.")
        r = WebSearchTool(max_results=8).execute(query=str(que))
        if not r.success:
            raise ErrorHerramienta("La búsqueda ha fallado. Prueba con otras palabras o abre directamente una web que conozcas.")
        self.puesto.apuntar(r.content)
        return r.content


class _EnWeb(_Suya):
    """Las que usan la pestaña."""

    espera_s = 75.0

    def _hacer(self, que: Any) -> Any:
        try:
            return que()
        except NoAbre as exc:
            raise ErrorHerramienta(str(exc)) from None

    def _leer(self, p: Pagina, parte: int = 1, cambio: str = "") -> str:
        self.puesto.trabajo.vistas.update(_llana(e["url"]) for e in p.elementos if e.get("url"))
        self.puesto.apuntar(f"{p.url} {p.texto}")
        if cambio:
            return f"Sigues en {p.titulo or p.url}. Lo nuevo en la página:\n{trocear(cambio, self.puesto.largo)[0]}"
        return p.contar(parte, self.puesto.largo)


class AbrirWeb(_EnWeb):
    tool_id = "abrir_web"
    descripcion = ("Abre una página o un PDF de Internet y te da su texto. Los enlaces, botones y campos llevan un número, como [#12], para usarlos con "
                   "pulsar_web y escribir_web.")
    parametros = {"url": {"type": "string", "description": "Dirección completa. Mejor una que haya salido en una búsqueda o en otra página que una de memoria."},
                  "parte": {"type": "integer", "description": "Si la página es larga, qué parte (la 1 si no lo dices)."}}
    obligatorios = ("url",)

    def hacer(self, url: Any, parte: Any = 1) -> str:
        p = self._hacer(lambda: self.puesto.pestana.abrir(con_esquema(url)))
        self.puesto.apuntar(con_esquema(url))
        return self._leer(p, entero(parte, 1, 1, 999))


class PulsarWeb(_EnWeb):
    tool_id = "pulsar_web"
    descripcion = "Pulsa un enlace, un botón o una casilla de la página abierta, por su número. Te da la página nueva, o lo que ha cambiado."
    parametros = {"numero": {"type": "integer", "description": "El número que lleva al lado: 12 para [#12]."}}
    obligatorios = ("numero",)

    def hacer(self, numero: Any) -> str:
        p, cambio = self._hacer(lambda: self.puesto.pestana.pulsar(entero(numero, 0, 0, 9999)))
        return self._leer(p, cambio=cambio)


class EscribirWeb(_EnWeb):
    tool_id = "escribir_web"
    descripcion = ("Escribe en los campos de la página abierta, o elige en sus listas. Para buscar dentro de una web: un solo campo y sin `pulsar`. Para un "
                   "formulario: todos los campos de una vez y en `pulsar` el botón que lo envía; se le pide permiso al usuario.")
    parametros = {
        "campos": {"type": "array", "description": "Qué se escribe y dónde.", "items": {"type": "object", "required": ["numero", "texto"], "properties": {
            "numero": {"type": "integer", "description": "El número del campo: 5 para [#5]."}, "texto": {"type": "string"}}}},
        "pulsar": {"type": "integer", "description": "Número del botón que se pulsa al acabar. Solo si hace falta."}}
    obligatorios = ("campos",)

    def hacer(self, campos: Any, pulsar: Any = 0) -> str:
        lista = campos_de(campos)
        if not lista:
            raise ErrorHerramienta('Faltan los campos. Por ejemplo: campos=[{"numero": 5, "texto": "botas"}]')
        p, cambio = self._hacer(lambda: self.puesto.pestana.escribir(lista, entero(pulsar, 0, 0, 9999)))
        return self._leer(p, cambio=cambio)


# ── Documentos ──


class GuardarDocumento(_Suya):
    tool_id = "guardar_documento"
    descripcion = ("Guarda un documento en tu carpeta. El tipo sale del nombre: informe.docx (Word), informe.pdf, tabla.xlsx (Excel), tabla.csv, pagina.html, notas.md "
                   "o notas.txt. Escribe el contenido en Markdown; para .xlsx y .csv, una tabla en Markdown (en .xlsx, «# Nombre» empieza otra hoja y valen "
                   "fórmulas como =SUM(B2:B9)). Para un total, una última fila «Total».")
    parametros = {"nombre": {"type": "string", "description": "Nombre con su terminación, sin carpeta. Por ejemplo: Precios de botas.xlsx"},
                  "contenido": {"type": "string", "description": "Todo el contenido, no un resumen."},
                  "anadir": {"type": "boolean", "description": "true: añade al final del que ya hay (filas en .xlsx y .csv). Para apuntar algo cada día."}}
    obligatorios = ("nombre", "contenido")
    espera_s = 90.0

    def hacer(self, nombre: Any, contenido: Any, anadir: Any = False) -> str:
        t, perfil = self.puesto.testigo, self.puesto.perfil
        ampliar = anadir is True or str(anadir).casefold() == "true"
        try:
            with self.puesto.trabajo.candado:
                ruta = documentos.guardar(perfil.propia, str(nombre), str(contenido), a_pdf=self.puesto.trabajo.navegador.pdf, mios=t.archivos, ampliar=ampliar)
        except NoAbre as exc:
            raise ErrorHerramienta(str(exc)) from None
        if str(ruta) not in t.archivos:
            t.archivos.append(str(ruta))
        return f"Guardado: {ruta}" + ("" if ampliar else documentos.cuentas(str(contenido), ruta.suffix))


class LeerDocumento(_Suya):
    tool_id = "leer_documento"
    descripcion = "Lee un documento: Word, Excel, PDF, CSV, web guardada o texto. Los de tu carpeta, por su nombre; los demás, con la ruta completa."
    parametros = {"ruta": {"type": "string", "description": "Nombre si es de tu carpeta, o ruta completa."},
                  "parte": {"type": "integer", "description": "Si es largo, qué parte (la 1 si no lo dices)."}}
    obligatorios = ("ruta",)
    espera_s = 90.0

    def hacer(self, ruta: Any, parte: Any = 1) -> str:
        archivo = Path(self.puesto.perfil.completar(ruta))
        texto = documentos.leer(archivo)
        self.puesto.apuntar(texto)
        partes = trocear(texto, self.puesto.largo)
        n = min(entero(parte, 1, 1, 9999), len(partes))
        if len(partes) == 1:
            return partes[0]
        return f"{archivo.name}, parte {n} de {len(partes)}\n{partes[n - 1]}" + (
            f"\n(Sigue: leer_documento con la misma ruta y parte={n + 1})" if n < len(partes) else "")


class OrdenarArchivos(_Suya):
    tool_id = "ordenar_archivos"
    descripcion = ("Mueve o cambia el nombre de muchos archivos de una vez. Crea las carpetas que falten y nunca pisa ni borra nada. El usuario ve la lista entera y "
                   "da un solo permiso: mándalos todos juntos.")
    parametros = {"cambios": {"type": "array", "description": "Cada archivo, con sus rutas completas.", "items": {"type": "object", "required": ["de", "a"], "properties": {
        "de": {"type": "string", "description": "Dónde está ahora."}, "a": {"type": "string", "description": "Dónde tiene que quedar, con su nombre."}}}}}
    obligatorios = ("cambios",)
    espera_s = 600.0

    def hacer(self, cambios: Any) -> str:
        lista = cambios_de(cambios, self.puesto.perfil)
        if not lista or len(lista) > MAX_CAMBIOS:
            raise ErrorHerramienta(f"Manda entre 1 y {MAX_CAMBIOS} cambios, cada uno con «de» y «a».")
        hechos, fallos = 0, []
        for de, a in lista:
            o, d = Path(de), Path(a)
            try:
                if not o.exists():
                    raise OSError("no existe")
                if d.exists():
                    raise OSError("ya hay otro con ese nombre en el destino")
                d.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(o), str(d))
                self.puesto.testigo.movidos.append(str(d))
                hechos += 1
            except (OSError, shutil.Error) as exc:
                fallos.append(f"- {o.name}: {exc}")
        texto = f"Movidos {hechos} de {len(lista)}."
        if fallos:
            texto += " Estos no:\n" + "\n".join(fallos[:50])
        if not hechos:
            raise ErrorHerramienta(texto)
        return texto


def de(puesto: Puesto) -> list[Any]:
    """Las herramientas de ese perfil, sin contar «repartir», que va en equipo.py."""
    from openjarvis.tools.calculator import CalculatorTool

    from jarvis_ext.herramientas.archivos import BuscarArchivos, ListarCarpeta

    usa, suyas = puesto.perfil.usa, [GuardarDocumento(puesto), LeerDocumento(puesto), ListarCarpeta(), BuscarArchivos(), CalculatorTool()]
    if "web" in usa:
        suyas += [BuscarWeb(puesto), AbrirWeb(puesto), PulsarWeb(puesto), EscribirWeb(puesto)]
    if "mover" in usa:
        suyas.append(OrdenarArchivos(puesto))
    if "ordenes" in usa:
        from jarvis_ext.herramientas.terminal import PowerShell

        suyas.append(PowerShell())
    if "correo" in usa:
        from jarvis_ext.herramientas import google

        suyas += [h() for h in google.HERRAMIENTAS]
    if not puesto.perfil.de_internet:
        from jarvis_ext.herramientas import sistema

        suyas += [h() for h in sistema.HERRAMIENTAS]
    return suyas

