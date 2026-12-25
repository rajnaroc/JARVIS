"""Los documentos de los agentes: guardarlos en su carpeta y leer los que ya tienes.

- El modelo escribe siempre texto: Markdown para .docx, .pdf y .html, y una tabla (en Markdown o CSV) para .xlsx y .csv.
- Nada de lo que escribe se ejecuta: ni HTML ni JavaScript suyos, ni imágenes de fuera, y en Excel solo unas pocas fórmulas.
- No se pisa nada de otro día: si el nombre ya existe, se guarda con un número detrás.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import os
import re
import zipfile
from collections.abc import Callable, Iterator
from itertools import groupby
from pathlib import Path
from typing import Any

from jarvis_ext.herramientas._base import ErrorHerramienta

FORMATOS = (".docx", ".pdf", ".xlsx", ".csv", ".html", ".md", ".txt")
SE_AMPLIAN = (".xlsx", ".csv", ".md", ".txt")
MAX_LETRAS = 400_000
MAX_ARCHIVO = 50 * 1024 * 1024
MAX_ABIERTO = 300 * 1024 * 1024  # lo que ocupa un .docx o .xlsx al abrirlo
MAX_LEIDO = 2_000_000
_NO_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")

# ── Guardar ──


def guardar(carpeta: Path, nombre: str, contenido: str, *, a_pdf: Callable[[str], bytes], mios: list[str], ampliar: bool = False) -> Path:
    """Guarda el documento y dice dónde. `mios`: los que ya ha guardado este trabajo, que sí se pueden corregir."""
    nombre = nombre_limpio(nombre)
    ext = Path(nombre).suffix.lower()
    texto = _NO_XML.sub("", contenido.replace("\r\n", "\n"))
    if not texto.strip():
        raise ErrorHerramienta("El documento está vacío: escribe su contenido.")
    if len(texto) > MAX_LETRAS:
        raise ErrorHerramienta(f"Es demasiado largo ({len(texto)} letras; caben {MAX_LETRAS}). Repártelo en varios.")
    if ext in (".docx", ".pdf", ".html") and re.match(r"\s*<(?:!doctype|html|head|body|div|table)\b", texto, re.IGNORECASE):
        raise ErrorHerramienta(f"Escribe el contenido en Markdown, no en HTML: yo lo convierto en {ext}.")
    destino = carpeta / nombre
    ampliar = ampliar and destino.is_file()
    if ampliar and ext not in SE_AMPLIAN:
        raise ErrorHerramienta(f"A un {ext} no se le puede añadir: solo a {', '.join(SE_AMPLIAN)}. Guárdalo entero otra vez.")
    if not ampliar and destino.exists() and str(destino) not in mios:
        destino = next(d for n in range(2, 10_000) if not (d := carpeta / f"{destino.stem} ({n}){ext}").exists())
    titulo = _titulo(texto) or destino.stem
    if ext == ".docx":
        datos = _word(texto, titulo)
    elif ext == ".pdf":
        datos = a_pdf(_web(texto, titulo))
    elif ext == ".html":
        datos = _web(texto, titulo).encode()
    elif ext == ".xlsx":
        datos = _excel(texto, destino if ampliar else None)
    elif ext == ".csv":
        datos = _csv(texto, destino if ampliar else None)
    else:
        datos = ((destino.read_text("utf-8").rstrip() + "\n\n" if ampliar else "") + texto.strip() + "\n").encode()
    carpeta.mkdir(parents=True, exist_ok=True)
    _escribir(destino, datos)
    return destino


def _escribir(destino: Path, datos: bytes) -> None:
    """Entero o nada: si algo falla, queda el que había."""
    temporal = destino.with_name(destino.name + ".tmp")
    try:
        temporal.write_bytes(datos)
        os.replace(temporal, destino)
    except OSError as exc:
        temporal.unlink(missing_ok=True)
        if isinstance(exc, PermissionError):
            raise ErrorHerramienta(f"No se puede escribir en {destino.name}: seguramente está abierto en otro programa.") from exc
        raise ErrorHerramienta(f"No se ha podido guardar {destino.name}: {exc}") from exc


def nombre_limpio(nombre: str) -> str:
    """Solo el nombre, sin carpetas, y de un tipo de los que se saben hacer."""
    nombre = re.sub(r'[\x00-\x1f<>:"|?*]', " ", re.split(r"[\\/]", nombre.strip())[-1])
    nombre = re.sub(r"\s+", " ", nombre).strip(" .")
    base, ext = os.path.splitext(nombre)
    if not base or ext.lower() not in FORMATOS:
        raise ErrorHerramienta(f"El nombre tiene que acabar en {', '.join(FORMATOS)}. Por ejemplo: informe.docx")
    if re.fullmatch(r"(?i)con|prn|aux|nul|(?:com|lpt)[\d¹²³]", base.split(".")[0].strip()):
        base = f"_{base}"
    return base[:100].rstrip(" .") + ext.lower()


def _titulo(texto: str) -> str:
    m = re.search(r"^#{1,3}\s+(.+?)\s*#*$", texto, re.MULTILINE)
    return re.sub(r"[*_`]|\[([^\]]*)\]\([^)]*\)", r"\1", m[1])[:200] if m else ""


# ── Markdown: Word, PDF y web ──


def _markdown() -> Any:
    from markdown_it import MarkdownIt

    # Sin HTML (sale escrito tal cual) y sin imágenes, que habría que pedir a Internet.
    return MarkdownIt("commonmark", {"html": False, "linkify": False}).enable(["table", "strikethrough"]).disable("image")


ESTILO = """
@page { size: A4; margin: 20mm 18mm 18mm }
body { font: 11pt/1.55 "Segoe UI", Calibri, sans-serif; color: #1b1f24; max-width: 46rem; margin: 0 auto; overflow-wrap: break-word }
h1, h2, h3, h4 { line-height: 1.25; color: #12324f; break-after: avoid; margin: 1.5em 0 .5em } h1 { font-size: 1.9em; margin-top: 0 } h2 { font-size: 1.4em } h3 { font-size: 1.15em }
a { color: #0b5cad } p, ul, ol { margin: .6em 0 } li { margin: .2em 0 }
table { border-collapse: collapse; width: 100%; margin: 1em 0; font-size: .93em } tr { break-inside: avoid }
th, td { border-bottom: 1px solid #d5dbe1; padding: .4em .6em; text-align: left; vertical-align: top } th { background: #eaf0f6; border-bottom: 2px solid #9db4c9 }
code { font: .9em Consolas, monospace; background: #f1f3f5; padding: .1em .3em; border-radius: 3px } pre { background: #f1f3f5; padding: .8em 1em; white-space: pre-wrap } pre code { padding: 0 }
blockquote { margin: 1em 0; padding: .1em 1em; border-left: 3px solid #9db4c9; color: #47525d } hr { border: 0; border-top: 1px solid #d5dbe1; margin: 1.5em 0 }
"""


def _web(texto: str, titulo: str) -> str:
    from html import escape

    return (f'<!doctype html><html lang="es"><head><meta charset="utf-8"><title>{escape(titulo)}</title>'
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
            f'<meta name="viewport" content="width=device-width"><style>{ESTILO}</style></head><body>{_markdown().render(texto)}</body></html>')


def _word(texto: str, titulo: str) -> bytes:
    w = _Word(titulo)
    w.escribir(_markdown().parse(texto))
    salida = io.BytesIO()
    w.doc.save(salida)
    return salida.getvalue()


class _Word:
    """Pasa las piezas del Markdown a los estilos normales de Word, para que se pueda seguir editando."""

    AZUL = "12324F"

    def __init__(self, titulo: str) -> None:
        from docx import Document
        from docx.oxml.ns import qn
        from docx.shared import Pt, RGBColor

        self.doc = Document()
        self.doc.core_properties.title, self.doc.core_properties.author, self.doc.core_properties.comments = titulo, "JARVIS", ""
        for x in self.doc.styles.element.iter(qn("w:lang")):
            x.set(qn("w:val"), "es-ES")
        for nombre, letra, antes, despues in (("Normal", 11, 0, 6), ("Heading 1", 20, 14, 6), ("Heading 2", 15, 14, 4), ("Heading 3", 12.5, 10, 3), ("Heading 4", 11, 8, 2)):
            e = self.doc.styles[nombre]
            e.font.name, e.font.size = "Calibri", Pt(letra)
            fuentes = e.element.get_or_add_rPr().get_or_add_rFonts()
            for a in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):  # mandarían sobre el nombre
                fuentes.attrib.pop(qn(f"w:{a}"), None)
            e.paragraph_format.space_before, e.paragraph_format.space_after = Pt(antes), Pt(despues)
            if nombre != "Normal":
                e.font.color.rgb = RGBColor.from_string(self.AZUL)
        self._listas: list[int] = []  # 0: con puntos; si no, su numeración
        self._cita = 0

    def escribir(self, piezas: list[Any]) -> None:
        parrafo: Any = None
        seguido = False  # ¿segundo párrafo del mismo punto?
        tabla: list[list[tuple[Any, str]]] | None = None
        for t in piezas:
            if t.type == "table_open":
                tabla = []
            elif t.type == "table_close":
                self._tabla(tabla or [])
                tabla = None
            elif tabla is not None:
                if t.type == "tr_open":
                    tabla.append([])
                elif t.type in ("th_open", "td_open"):
                    alinea = str(t.attrGet("style") or "").rsplit(":", 1)[-1]
                elif t.type == "inline":
                    tabla[-1].append((t, alinea))
            elif t.type in ("bullet_list_open", "ordered_list_open"):
                self._listas.append(0)
                if t.type.startswith("ordered"):
                    self._listas[-1] = self._numeracion(int(t.attrGet("start") or 1))
            elif t.type in ("bullet_list_close", "ordered_list_close"):
                self._listas.pop()
            elif t.type == "list_item_open":
                seguido = False
            elif t.type in ("blockquote_open", "blockquote_close"):
                self._cita += 1 if t.type.endswith("open") else -1
            elif t.type == "heading_open":
                parrafo = self.doc.add_paragraph(style=f"Heading {min(int(t.tag[1]), 4)}")
            elif t.type == "paragraph_open":
                parrafo, seguido = self._parrafo(seguido), True
            elif t.type == "inline":
                self._linea(parrafo, t.children or [])
            elif t.type in ("fence", "code_block"):
                self._codigo(t.content.rstrip("\n"))
            elif t.type == "hr":
                self._borde(self.doc.add_paragraph(), "bottom")

    def _parrafo(self, seguido: bool) -> Any:
        from docx.shared import Cm

        if self._listas:
            nivel, numero = min(len(self._listas), 3), self._listas[-1]
            p = self.doc.add_paragraph(style=("List Continue" if seguido else "List Number" if numero else "List Bullet") + (f" {nivel}" if nivel > 1 else ""))
            p.paragraph_format.space_after = 0
            if numero and not seguido:
                numeros = p._p.get_or_add_pPr().get_or_add_numPr()
                numeros.get_or_add_ilvl().val, numeros.get_or_add_numId().val = 0, numero
            return p
        p = self.doc.add_paragraph()
        if self._cita:
            p.paragraph_format.left_indent = Cm(0.6 * self._cita)
            self._borde(p, "left")
        return p

    def _numeracion(self, desde: int) -> int:
        """Una cuenta nueva: si no, Word seguiría desde el último número de la lista anterior."""
        nivel = min(len(self._listas), 3)
        de_estilo = self.doc.styles["List Number" + (f" {nivel}" if nivel > 1 else "")].element.pPr.numPr.numId.val
        todas = self.doc.part.numbering_part.element
        nueva = todas.add_num(todas.num_having_numId(de_estilo).abstractNumId.val)
        nueva.add_lvlOverride(ilvl=0).add_startOverride(desde)
        return int(nueva.numId)

    def _linea(self, p: Any, trozos: list[Any], negrita: bool = False) -> None:
        from docx.shared import Pt, RGBColor

        puesto = {"strong": int(negrita), "em": 0, "s": 0}
        enlace: Any = None
        for t in trozos:
            nombre, _, que = t.type.rpartition("_")
            if nombre in puesto:
                puesto[nombre] += 1 if que == "open" else -1
                continue
            if nombre == "link":
                enlace = self._enlace(p, str(t.attrGet("href") or "")) if que == "open" else None
                continue
            r = p.add_run(" " if t.type == "softbreak" else t.content)
            if t.type == "hardbreak":
                r.add_break()
            r.bold, r.italic, r.font.strike = puesto["strong"] > 0 or None, puesto["em"] > 0 or None, puesto["s"] > 0 or None
            if t.type == "code_inline":
                r.font.name, r.font.size = "Consolas", Pt(10)
            if enlace is not None:
                r.font.color.rgb, r.font.underline = RGBColor(0x0B, 0x5C, 0xAD), True
                enlace.append(r._r)

    @staticmethod
    def _enlace(p: Any, url: str) -> Any:
        from docx.opc.constants import RELATIONSHIP_TYPE
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        if not re.match(r"(?i)https?://|mailto:", url):
            return None
        e = OxmlElement("w:hyperlink")
        e.set(qn("r:id"), p.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
        p._p.append(e)
        return e

    def _codigo(self, texto: str) -> None:
        from docx.shared import Pt

        p = self.doc.add_paragraph()
        r = p.add_run(texto)
        r.font.name, r.font.size = "Consolas", Pt(9.5)
        self._fondo(p._p.get_or_add_pPr(), "F1F3F5")

    def _tabla(self, filas: list[list[tuple[Any, str]]]) -> None:
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml import OxmlElement
        from docx.shared import Pt

        if not filas:
            return
        tabla = self.doc.add_table(len(filas), max(len(f) for f in filas), style="Table Grid")
        for i, fila in enumerate(filas):
            for j, (t, alinea) in enumerate(fila):
                celda = tabla.cell(i, j)
                p = celda.paragraphs[0]
                p.paragraph_format.space_after = Pt(2)
                p.alignment = {"right": WD_ALIGN_PARAGRAPH.RIGHT, "center": WD_ALIGN_PARAGRAPH.CENTER}.get(alinea)
                self._linea(p, t.children or [], negrita=i == 0)
                if i == 0:
                    self._fondo(celda._tc.get_or_add_tcPr(), "EAF0F6")
        tabla.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))  # se repite en cada página
        self.doc.add_paragraph().paragraph_format.space_after = Pt(2)

    @staticmethod
    def _fondo(donde: Any, color: str) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        e = OxmlElement("w:shd")
        for k, v in (("val", "clear"), ("color", "auto"), ("fill", color)):
            e.set(qn(f"w:{k}"), v)
        donde.append(e)

    @staticmethod
    def _borde(p: Any, lado: str) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        bordes, e = OxmlElement("w:pBdr"), OxmlElement(f"w:{lado}")
        for k, v in (("val", "single"), ("sz", "8"), ("space", "6"), ("color", "9DB4C9")):
            e.set(qn(f"w:{k}"), v)
        bordes.append(e)
        # Word exige un orden: el borde va antes que el espaciado y la sangría.
        propiedades = p._p.get_or_add_pPr()
        antes = next((x for x in propiedades if x.tag in (qn("w:shd"), qn("w:spacing"), qn("w:ind"), qn("w:jc"))), None)
        propiedades.append(bordes) if antes is None else antes.addprevious(bordes)


# ── Tablas: Excel y CSV ──

_FUNCIONES = {"SUMA": "SUM", "PROMEDIO": "AVERAGE", "MIN": "MIN", "MAX": "MAX", "CONTAR": "COUNT", "CONTARA": "COUNTA", "REDONDEAR": "ROUND", "SI": "IF",
              "SUMAR.SI": "SUMIF", "CONTAR.SI": "COUNTIF", "PRODUCTO": "PRODUCT", "ABS": "ABS", "MEDIANA": "MEDIAN", "Y": "AND", "O": "OR"}
_PERMITIDAS = frozenset(_FUNCIONES.values())
_MONEDAS = {"€": '#,##0.00 "€"', "EUR": '#,##0.00 "€"', "$": '"$"#,##0.00', "USD": '"$"#,##0.00', "£": '"£"#,##0.00'}
_TOTAL = re.compile(r"\W*total(?:es)?\b", re.IGNORECASE)
NUMERO = re.compile(r"[-−+]?(?:\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d{1,3}(?:,\d{3})+\.\d+|\d+(?:[.,]\d+)?)")


def _hojas(texto: str) -> list[tuple[str, list[list[str]]]]:
    """Cada «# Nombre» empieza una hoja. Dentro, una tabla en Markdown o en CSV."""
    hojas: list[tuple[str, list[list[str]]]] = [("", [])]
    suelto: list[str] = []

    def vaciar() -> None:
        if suelto:
            hojas[-1][1].extend(_de_csv("\n".join(suelto)))
            suelto.clear()

    for linea in texto.split("\n"):
        limpia = linea.strip()
        if m := re.match(r"#{1,6}\s+(.+?)\s*#*$", limpia):
            vaciar()
            if hojas[-1][1]:
                hojas.append(("", []))
            hojas[-1] = (m[1], [])
        elif limpia.startswith("|"):
            vaciar()
            celdas = [c.replace("\\|", "|").strip() for c in re.split(r"(?<!\\)\|", limpia.strip("|") if not limpia.endswith("\\|") else limpia[1:])]
            if not all(re.fullmatch(r":?-+:?", c) for c in celdas):
                hojas[-1][1].append(celdas)
        elif not limpia.startswith("```"):
            suelto.append(linea) if limpia else vaciar()
    vaciar()
    hojas = [(n, f) for n, f in hojas if f]
    if not hojas or all(len(f) == 1 for _, filas in hojas for f in filas) and sum(len(f) for _, f in hojas) < 2:
        raise ErrorHerramienta("Ahí no hay ninguna tabla. Escríbela en Markdown (| Producto | Precio |) o en CSV; «# Nombre» empieza otra hoja.")
    return hojas


def _de_csv(texto: str) -> list[list[str]]:
    primera = texto.split("\n", 1)[0]
    separa = max(";\t,", key=lambda c: (primera.count(c) > 0, -";\t,".index(c)))
    return [[c.strip() for c in f] for f in csv.reader(io.StringIO(texto), delimiter=separa, skipinitialspace=True) if any(c.strip() for c in f)]


def _valor(texto: str) -> tuple[Any, str, str]:
    """El dato de una celda, su formato y su enlace."""
    texto = re.sub(r"^(\*\*|__|\*|_|`)(.+)\1$", r"\2", texto.strip())
    if m := re.fullmatch(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", texto):
        return m[1], "", m[2]
    if re.fullmatch(r"https?://\S+", texto):
        return texto, "", texto
    if texto.startswith("="):
        return _formula(texto) or texto, "", ""
    for patron, orden in ((r"(\d{4})-(\d\d)-(\d\d)", (1, 2, 3)), (r"(\d\d?)/(\d\d?)/(\d{4})", (3, 2, 1))):
        if m := re.fullmatch(patron, texto):
            try:
                return dt.date(*(int(m[i]) for i in orden)), "dd/mm/yyyy", ""
            except ValueError:
                return texto, "", ""
    moneda = next((s for s in _MONEDAS if texto.endswith(s) or texto.startswith(s)), "")
    por_ciento = texto.endswith("%")
    numero = texto.removesuffix("%").removesuffix(moneda).removeprefix(moneda).strip() if moneda or por_ciento else texto
    if not NUMERO.fullmatch(numero) or re.match(r"[-−+]?0\d", numero) or len(re.sub(r"\D", "", numero)) > 15:
        return texto, "", ""  # también los códigos postales y los números muy largos
    n = a_numero(numero)
    if por_ciento:
        return n / 100, "0%" if n == int(n) else "0.0#%", ""
    return n, _MONEDAS.get(moneda, "#,##0.##" if isinstance(n, float) else "#,##0" if abs(n) >= 10_000 else ""), ""


def a_numero(t: str) -> int | float:
    t = t.replace("−", "-").lstrip("+")
    if re.search(r",\d{3}\.", t):  # 1,234.56
        t = t.replace(",", "")
    elif "," in t or re.fullmatch(r"-?(?:[1-9]\d{0,2}(?:\.\d{3})+|\d{1,3}(?:\.\d{3}){2,})", t):  # 1.234,56 y 1.234
        t = t.replace(".", "").replace(",", ".")
    return float(t) if "." in t else int(t)


def _formula(texto: str) -> str:
    """La fórmula, si solo usa celdas, números y las cuentas de siempre. Si no, vacío: se escribirá como texto."""
    sin_textos = re.sub(r'"[^"]*"', '""', texto[1:])
    if not re.fullmatch(r'[A-Za-z0-9ÁÉÍÓÚáéíóú:+\-*/(),;.$ <>="&%]*', sin_textos):
        return ""
    trozos = re.split(r'("[^"]*")', texto[1:])
    en_espanol = ";" in sin_textos
    for i in range(0, len(trozos), 2):
        if en_espanol:
            trozos[i] = trozos[i].replace(",", ".").replace(";", ",")
        trozos[i] = re.sub(r"([A-Za-z.]+)\s*\(", lambda m: _FUNCIONES.get(m[1].upper(), m[1].upper()) + "(", trozos[i])
    final = "".join(trozos)
    usadas = re.findall(r"([A-Za-z.][\w.]*)\s*\(", re.sub(r'"[^"]*"', '""', final))
    return f"={final}" if final.strip() and all(f in _PERMITIDAS for f in usadas) else ""


def _excel(texto: str, anterior: Path | None) -> bytes:
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    libro = load_workbook(anterior) if anterior else Workbook()
    if not anterior:
        libro.remove(libro.active)
    for n, (nombre, filas) in enumerate(_hojas(texto)):
        nombre = re.sub(r"[\[\]:*?/\\']", " ", re.sub(r"[*_`]", "", nombre)).strip()[:31]
        hoja = libro[nombre] if nombre in libro.sheetnames else libro.worksheets[0] if anterior and not nombre and n == 0 else libro.create_sheet(nombre or f"Hoja {len(libro.sheetnames) + 1}")
        nueva = hoja.max_row == 1 and hoja["A1"].value is None
        if not nueva and [str(c.value or "").casefold() for c in hoja[1]][:len(filas[0])] == [str(_valor(c)[0]).casefold() for c in filas[0]]:
            filas = filas[1:]  # la cabecera ya está
        total = _es_total(filas[-1])
        for i, fila in enumerate(filas, 1 if nueva else hoja.max_row + 1):
            for j, c in enumerate(fila, 1):
                celda = hoja.cell(i, j)
                valor, formato, enlace = _valor(c)
                if i > 1 and re.match(r"=(SUM|AVERAGE|MIN|MAX|MEDIAN)\(", str(valor)):
                    formato = hoja.cell(i - 1, j).number_format  # en euros, si la columna va en euros
                _poner(celda, valor, formato)
                if total and fila is filas[-1]:
                    celda.font = Font(bold=True)
                if enlace:
                    celda.hyperlink, celda.font = enlace, Font(color="0B5CAD", underline="single")
                if isinstance(valor, str) and len(valor) > 45:
                    celda.alignment = Alignment(wrap_text=True, vertical="top")
        if nueva and len(filas) > 1:
            for celda in hoja[1]:
                celda.font, celda.fill = Font(bold=True, color="12324F"), PatternFill("solid", fgColor="EAF0F6")
            hoja.freeze_panes = "A2"
        ultima = hoja.max_row - total  # al ordenar por una columna, el total no se mueve
        hoja.auto_filter.ref = f"A1:{get_column_letter(hoja.max_column)}{ultima}" if ultima > 2 else None
        for i, columna in enumerate(hoja.iter_cols(max_row=min(hoja.max_row, 500)), 1):
            hoja.column_dimensions[get_column_letter(i)].width = min(max((len(str(c.value or "")) for c in columna), default=8) + 3, 60)
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def _poner(celda: Any, valor: Any, formato: str) -> None:
    formula = isinstance(valor, str) and valor.startswith("=") and _formula(valor) == valor
    celda.value = valor
    if isinstance(valor, str) and not formula:
        celda.data_type = "s"  # texto, aunque empiece por «=»
        celda.quotePrefix = valor[:1] in tuple("=+-@")
    if formato:
        celda.number_format = formato


def _csv(texto: str, anterior: Path | None) -> bytes:
    """Con punto y coma y la marca de UTF-8, que es como lo abre bien Excel en español."""
    hojas = _hojas(texto)
    if len(hojas) > 1:
        raise ErrorHerramienta("Un .csv solo lleva una tabla. Para varias, guárdalo como .xlsx.")
    filas = hojas[0][1]
    antes = anterior.read_bytes().decode("utf-8-sig") if anterior else ""
    if antes:
        cabecera = next(csv.reader(io.StringIO(antes), delimiter=";"), [])
        filas = filas[1:] if [c.casefold() for c in cabecera] == [c.casefold() for c in filas[0]] else filas
    salida = io.StringIO(newline="")
    csv.writer(salida, delimiter=";").writerows([[_celda_csv(c) for c in f] for f in filas])
    return b"\xef\xbb\xbf" + ((antes.rstrip("\r\n") + "\r\n" if antes else "") + salida.getvalue()).encode()


def _celda_csv(c: str) -> str:
    """Excel ejecutaría como fórmula lo que empiece así."""
    return f"'{c}" if c[:1] in tuple("=+-@\t\r") and isinstance(_valor(c)[0], str) else c


def _es_total(fila: list[str]) -> bool:
    return bool(_TOTAL.match(next((c for c in fila if c), "")))


def cuentas(texto: str, ext: str) -> str:
    """Lo que suma cada columna de dinero y el total que no cuadre: los modelos se equivocan al sumar de cabeza."""
    tablas = ["\n".join(g) for es, g in groupby(texto.replace("\r\n", "\n").split("\n"), lambda x: x.strip().startswith("|")) if es]
    simbolos = {formato: signo for signo, formato in _MONEDAS.items() if len(signo) == 1}
    suman, mal = [], []
    for tabla in tablas or ([texto] if ext in (".xlsx", ".csv") else []):
        try:
            hojas = _hojas(tabla)
        except ErrorHerramienta:
            continue
        for _, (cabecera, *filas) in hojas:
            total = filas.pop() if filas and _es_total(filas[-1]) else []
            for j, nombre in enumerate(cabecera):
                celdas = [_valor(f[j]) for f in filas if j < len(f) and f[j].strip(" -–—") and not f[0].casefold().startswith("subtotal")]
                formatos = {formato for _, formato, _ in celdas}
                if len(celdas) < 2 or len(formatos) != 1 or not formatos <= simbolos.keys():
                    continue
                signo, suma = simbolos[formatos.pop()], round(sum(v for v, _, _ in celdas), 2)
                puesto = _valor(total[j])[0] if j < len(total) else ""
                if not isinstance(puesto, int | float):
                    suman.append(f"«{nombre}», {_dinero(suma, signo)}")
                elif abs(puesto - suma) >= 0.005:
                    mal.append(f"El total de «{nombre}» está mal: la columna suma {_dinero(suma, signo)}.")
    return (("\nLo que suma cada columna, ya calculado: " + "; ".join(suman) + "." if suman else "")
            + ("\n" + " ".join(mal) + " Corrígelo en el documento y en tu respuesta." if mal else ""))


def _dinero(n: float, signo: str) -> str:
    return f"{n:,.2f}".translate(str.maketrans(",.", ".,")) + f" {signo}"


# ── Leer ──


def leer(ruta: Path, paginas: int = 200) -> str:
    """El texto de un documento. Los de Word y Excel, en Markdown. De un PDF, como mucho esas páginas."""
    ext = ruta.suffix.lower()
    if not ruta.is_file():
        raise ErrorHerramienta(f"No existe el archivo {ruta}")
    if ruta.stat().st_size > MAX_ARCHIVO:
        raise ErrorHerramienta(f"{ruta.name} pesa demasiado para leerlo (más de {MAX_ARCHIVO // 1024**2} MB).")
    if ext in (".doc", ".xls", ".ppt"):
        raise ErrorHerramienta(f"{ruta.name} es de un Office antiguo. Ábrelo y guárdalo como {ext}x para que lo pueda leer.")
    try:
        if ext == ".pdf":
            with ruta.open("rb") as f:
                texto = texto_de_pdf(f, paginas)
        elif ext in (".docx", ".xlsx", ".xlsm"):
            with zipfile.ZipFile(ruta) as z:
                if sum(i.file_size for i in z.infolist()) > MAX_ABIERTO:
                    raise ErrorHerramienta(f"{ruta.name} ocupa demasiado al abrirlo.")
            texto = "\n".join(_lineas_word(ruta) if ext == ".docx" else _lineas_excel(ruta))
        else:
            texto = _texto_plano(ruta.read_bytes(), ruta.name)
            if ext in (".html", ".htm"):
                from lxml import html

                pagina = html.document_fromstring(texto.encode(), parser=html.HTMLParser(encoding="utf-8"))
                for x in pagina.xpath("//script|//style|//noscript|//template"):
                    x.drop_tree()
                texto = re.sub(r"\s*\n\s*", "\n", pagina.text_content()).strip()
    except ErrorHerramienta:
        raise
    except PermissionError as exc:
        raise ErrorHerramienta(f"No se puede leer {ruta.name}: Windows no deja abrirlo.") from exc
    except Exception as exc:  # noqa: BLE001 - un documento roto falla de muchas formas
        raise ErrorHerramienta(f"No se puede leer {ruta.name}: está dañado o tiene contraseña ({type(exc).__name__}).") from exc
    if not texto.strip():
        raise ErrorHerramienta(f"{ruta.name} no tiene texto" + (": será un escaneado." if ext == ".pdf" else "."))
    return texto if len(texto) <= MAX_LEIDO else texto[:MAX_LEIDO] + "\n(Sigue, pero es demasiado largo.)"


def texto_de_pdf(f: Any, paginas: int = 200) -> str:
    import pdfplumber

    with pdfplumber.open(f) as pdf:
        hojas = [(p.extract_text() or "").strip() for p in pdf.pages[:paginas]]
        resto = len(pdf.pages) - len(hojas)
    if not any(hojas):
        return ""
    return "\n".join(f"— Página {i} —\n{t}" for i, t in enumerate(hojas, 1)) + (f"\n(Tiene {resto} páginas más.)" if resto else "")


def _texto_plano(datos: bytes, nombre: str) -> str:
    if datos.startswith((b"\xff\xfe", b"\xfe\xff")):
        return datos.decode("utf-16", "replace")
    if b"\x00" in datos[:8000]:
        raise ErrorHerramienta(f"{nombre} no es un documento de los que sé leer (Word, Excel, PDF, web o texto).")
    try:
        return datos.decode("utf-8-sig")
    except UnicodeDecodeError:
        return datos.decode("cp1252", "replace")


def _lineas_word(ruta: Path) -> Iterator[str]:
    from docx import Document
    from docx.table import Table

    for x in Document(str(ruta)).iter_inner_content():
        if isinstance(x, Table):
            for i, fila in enumerate(x.rows):
                celdas = [re.sub(r"\s+", " ", c.text).strip() for c in fila.cells]
                yield "| " + " | ".join(celdas) + " |"
                if i == 0:
                    yield "|" + "---|" * len(celdas)
            continue
        estilo, texto = (x.style.name if x.style else "") or "", x.text.strip()
        if m := re.match(r"(?:Heading|Título) (\d)", estilo):
            texto = "#" * int(m[1]) + " " + texto if texto else ""
        elif estilo.startswith(("List Bullet", "List Number")) and texto:
            texto = "- " + texto
        if texto:
            yield texto


def _lineas_excel(ruta: Path) -> Iterator[str]:
    from openpyxl import load_workbook

    valores, formulas = load_workbook(ruta, read_only=True, data_only=True), load_workbook(ruta, read_only=True)
    try:
        letras = 0
        for hoja in valores.worksheets:
            yield f"# {hoja.title}"
            for con_valor, con_formula in zip(hoja.iter_rows(values_only=True), formulas[hoja.title].iter_rows(values_only=True), strict=False):
                fila = [_celda(f if v is None else v) for v, f in zip(con_valor, con_formula, strict=False)]
                while fila and not fila[-1]:
                    fila.pop()
                if fila:
                    linea = "| " + " | ".join(fila) + " |"
                    letras += len(linea)
                    yield linea
                if letras > MAX_LEIDO:
                    return
    finally:
        valores.close()
        formulas.close()


def _celda(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        return f"{v:%d/%m/%Y}" if v.time() == dt.time() else f"{v:%d/%m/%Y %H:%M}"
    if isinstance(v, dt.date):
        return f"{v:%d/%m/%Y}"
    if isinstance(v, float):
        return f"{v:.10g}"
    return re.sub(r"\s+", " ", str(v)).strip()
