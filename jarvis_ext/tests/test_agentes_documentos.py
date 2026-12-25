"""Agentes: los documentos que guardan y los que leen."""

from __future__ import annotations

import datetime as dt
import zipfile

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook

from jarvis_ext.agentes import documentos as d
from jarvis_ext.agentes.navegador import Navegador
from jarvis_ext.herramientas._base import ErrorHerramienta

INFORME = """# Botas de agua: comparativa

La mejor es la **Azul** ([tienda](https://x.example/a)), con `cupón` y *envío* gratis.

## Pasos

1. Mirar
2. Comprar
   - con tarjeta
   - en mano

Otra cosa:

1. Empieza de nuevo

| Modelo | Precio |
|:--|--:|
| **Azul** | 29,90 € |
| Roja | 35 € |

> Una cita

```
x = 1
```

---

<script>alert(1)</script> ![foto](https://x.example/espia.png)
"""


def guardar(tmp_path, nombre, texto, **k):
    k.setdefault("mios", [])
    k.setdefault("a_pdf", lambda _: b"%PDF")
    return d.guardar(tmp_path, nombre, texto, **k)


def excel(ruta):
    return load_workbook(ruta)


def test_un_informe_de_word(tmp_path):
    ruta = guardar(tmp_path, "informe.docx", INFORME)
    doc = Document(str(ruta))
    estilos = {p.text: p.style.name for p in doc.paragraphs}
    assert estilos["Botas de agua: comparativa"] == "Heading 1" and estilos["Pasos"] == "Heading 2"
    assert estilos["Mirar"] == "List Number" and estilos["con tarjeta"] == "List Bullet 2"
    assert [c.text for c in doc.tables[0].rows[1].cells] == ["Azul", "29,90 €"] and doc.core_properties.title == "Botas de agua: comparativa"
    enlaces = [r.target_ref for r in doc.part.rels.values() if r.is_external]
    assert enlaces == ["https://x.example/a", "https://x.example/espia.png"]  # la foto queda como un enlace: no se pide
    parrafo = next(p for p in doc.paragraphs if p.text.startswith("La mejor"))
    assert [r.text for r in parrafo.runs if r.bold] == ["Azul"] and parrafo.hyperlinks[0].text == "tienda"
    cuentas = {p.text: p._p.pPr.numPr.numId.val for p in doc.paragraphs if p.style.name == "List Number"}
    assert cuentas["Mirar"] == cuentas["Comprar"] != cuentas["Empieza de nuevo"]
    assert "<script>alert(1)</script>" in "\n".join(estilos)


def test_word_de_ida_y_vuelta(tmp_path):
    texto = d.leer(guardar(tmp_path, "informe.docx", INFORME))
    assert "# Botas de agua: comparativa" in texto and "- Mirar" in texto and "| Azul | 29,90 € |" in texto and "(https" not in texto


def test_la_web_no_ejecuta_ni_pide_nada(tmp_path):
    html = guardar(tmp_path, "informe.html", INFORME).read_text("utf-8")
    assert "<script>" not in html and "&lt;script&gt;" in html and "<img" not in html and "default-src 'none'" in html
    assert '<a href="https://x.example/a">tienda</a>' in html and '<td style="text-align:right">35 €</td>' in html
    assert "Botas de agua: comparativa" in d.leer(tmp_path / "informe.html") and "font:" not in d.leer(tmp_path / "informe.html")


def test_un_pdf_de_verdad(tmp_path):
    n = Navegador()
    try:
        ruta = guardar(tmp_path, "informe.pdf", INFORME + "\n\nMás texto con ñ y €.\n" * 60, a_pdf=n.pdf)
    finally:
        n.cerrar()
    texto = d.leer(ruta)
    assert "Botas de agua: comparativa" in texto and "Azul 29,90 €" in texto and "Más texto con ñ y €." in texto and "— Página 2 —" in texto
    assert "\n1 / " in texto


def test_una_hoja_de_excel_con_datos_de_verdad(tmp_path):
    hoja = excel(guardar(tmp_path, "precios.xlsx", """
| Producto | Precio | Rebaja | Día | Código | Ficha |
|---|---:|---|---|---|---|
| **Bota** | 1.234,50 € | 12,5 % | 25/12/2026 | 08001 | [ver](https://x.example/1) |
| Zapato | 35 € | 5% | 2026-12-26 | 12345678901234567 | https://x.example/2 |
| Total | =SUMA(B2:B3) | =cmd\\|' /C calc'!A0 | 31/02/2026 | -5 | @x |
""")).active
    assert [c.value for c in hoja[2]] == ["Bota", 1234.5, 0.125, dt.datetime(2026, 12, 25), "08001", "ver"]
    assert hoja["B2"].number_format == '#,##0.00 "€"' and hoja["C2"].number_format == "0.0#%" and hoja["F2"].hyperlink.target == "https://x.example/1"
    assert hoja["C3"].value == 0.05 and hoja["E3"].value == "12345678901234567"
    assert (hoja["B4"].value, hoja["B4"].data_type) == ("=SUM(B2:B3)", "f") and hoja["C4"].data_type == "s"
    assert hoja["A1"].font.bold and hoja.freeze_panes == "A2"


@pytest.mark.parametrize(("texto", "valor"), [
    ("1.234", 1234), ("12.5", 12.5), ("0.125", 0.125), ("1,5", 1.5), ("1,234.56", 1234.56), ("1.234.567,8", 1234567.8), ("-3", -3), ("−3", -3), ("+7", 7), ("$5", 5),
    ("0", 0), ("0,5", 0.5), ("007", "007"), ("1.2.3", "1.2.3"), ("3 a 5", "3 a 5"), ("", ""), ("%", "%"), ("€", "€"), ("192.168.1.1", "192.168.1.1")])
def test_los_numeros_en_espanol(texto, valor):
    assert d._valor(texto)[0] == valor


@pytest.mark.parametrize(("formula", "queda"), [
    ("=SUMA(A1:A3)", "=SUM(A1:A3)"), ("=SI(A1>1,5;\"sí; ya\";0)", "=IF(A1>1.5,\"sí; ya\",0)"), ("=REDONDEAR(PROMEDIO(A1:A3);2)", "=ROUND(AVERAGE(A1:A3),2)"), ("=A1*1.21", "=A1*1.21"),
    ("=WEBSERVICE(\"http://x\")", ""), ("=HYPERLINK(\"http://x\",\"y\")", ""), ("=cmd|'/c calc'!A0", ""), ("='C:\\[x.xlsx]H'!A1", ""), ("=Hoja2!A1", ""), ("=", "")])
def test_solo_formulas_que_hacen_cuentas(formula, queda):
    assert d._formula(formula) == queda


def test_varias_hojas_y_en_csv(tmp_path):
    libro = excel(guardar(tmp_path, "dos.xlsx", "# Enero\nDía;Euros\n1;2,5\n\n# Feb/rero\n```csv\nDía,Euros\n1,\"2,5\"\n```"))
    assert libro.sheetnames == ["Enero", "Feb rero"] and libro["Enero"]["B2"].value == 2.5 and libro["Feb rero"]["B2"].value == 2.5


FACTURAS = "| Empresa | Importe | Días |\n|---|---|---|\n| Agua | 31,20 € | 90 |\n| Luz | 48,73 € | 30 |"


@pytest.mark.parametrize(("texto", "dice"), [
    (FACTURAS, ["ya calculado: «Importe», 79,93 €."]),
    (FACTURAS + "\n| **Total** | =SUM(B2:B3) | |", ["ya calculado: «Importe», 79,93 €."]),
    (FACTURAS + "\n| Total | **80,93 €** | |", ["El total de «Importe» está mal: la columna suma 79,93 €. Corrígelo"]),
    (FACTURAS + "\n| Total | 79,93 € | |", []),
    ("| a | b |\n|---|---|\n| Base | 1.000 € |\n| Subtotal | 1.000 € |\n| IVA | 210 € |\n| TOTAL | 1.210 € |", []),
    ("| a | b |\n|---|---|\n| x | 1 € |\n| y | 2 $ |", []), ("| Día | Máxima |\n|---|---|\n| lunes | 12 |\n| martes | 14 |", []),
    ("| a | b |\n|---|---|\n| x | 1.000 € |\n| y | - |\n| z | 2.500,5 € |\n\nAparte:\n\n| c | d |\n|---|---|\n| x | $5 |\n| y | $6 |",
     ["«b», 3.500,50 €; «d», 11,00 $."]),
    ("Nada que sumar, solo 3 €; y otros 4 €", [])])
def test_las_sumas_las_hace_el_programa(texto, dice):
    dicho = d.cuentas(texto, ".docx")
    assert all(x in dicho for x in dice) and bool(dicho) == bool(dice)


def test_el_total_de_una_hoja(tmp_path):
    hoja = excel(guardar(tmp_path, "f.xlsx", FACTURAS + "\n| **Total** | =SUMA(B2:B3) | |")).active
    assert (hoja["B4"].value, hoja["B4"].number_format, hoja["A4"].font.bold, hoja["A3"].font.bold) == ("=SUM(B2:B3)", '#,##0.00 "€"', True, False)
    assert hoja.auto_filter.ref == "A1:C3" and d.cuentas("Mes;Euros\nEne;1 €\nFeb;2 €", ".csv").endswith("«Euros», 3,00 €.")


def test_anadir_filas_cada_dia(tmp_path):
    guardar(tmp_path, "precios.xlsx", "| Día | Euros |\n|---|---|\n| 25/12/2026 | 10 |")
    ruta = guardar(tmp_path, "precios.xlsx", "| Día | Euros |\n|---|---|\n| 26/12/2026 | 11 |", ampliar=True)
    guardar(tmp_path, "precios.xlsx", "27/12/2026;12\n28/12/2026;13", ampliar=True)
    assert ruta.name == "precios.xlsx" and [c.value for c in excel(ruta).active["B"]] == ["Euros", 10, 11, 12, 13]
    for t in ("día;nota\n1;=1+1", "Día;Nota\n2;+34 600\n3;-5"):
        ruta = guardar(tmp_path, "diario.csv", t, ampliar=True)
    assert ruta.read_bytes().decode("utf-8-sig") == "día;nota\r\n1;'=1+1\r\n2;'+34 600\r\n3;-5\r\n"
    guardar(tmp_path, "notas.md", "Uno")
    assert guardar(tmp_path, "notas.md", "Dos", ampliar=True).read_text("utf-8") == "Uno\n\nDos\n"
    guardar(tmp_path, "x.docx", "Uno")
    with pytest.raises(ErrorHerramienta, match="no se le puede añadir"):
        guardar(tmp_path, "x.docx", "Dos", ampliar=True)


def test_no_pisa_lo_de_otro_dia(tmp_path):
    una = guardar(tmp_path, "a.md", "uno")
    otra = guardar(tmp_path, "a.md", "dos")
    misma = guardar(tmp_path, "a (2).md", "dos, corregido", mios=[str(otra)])
    assert (una.read_text("utf-8"), otra.name, misma) == ("uno\n", "a (2).md", otra) and otra.read_text("utf-8") == "dos, corregido\n"


@pytest.mark.parametrize(("nombre", "queda"), [
    ("informe.docx", "informe.docx"), (r"C:\Windows\System32\x.txt", "x.txt"), ("../../x.md", "x.md"), ("a:b?.csv", "a b.csv"), ("CON.txt", "_CON.txt"), ("x.PDF", "x.pdf"),
    ("  raro .. .md", "raro.md"), ("v1.2.md", "v1.2.md")])
def test_nombres(nombre, queda):
    assert d.nombre_limpio(nombre) == queda


@pytest.mark.parametrize("nombre", ["x.exe", "x.ps1", "x", ".md", "", "x.md.bat", "x.docm", "x.xlsm", "x.lnk", "x.url"])
def test_solo_documentos(nombre):
    with pytest.raises(ErrorHerramienta, match="tiene que acabar en"):
        d.nombre_limpio(nombre)


@pytest.mark.parametrize(("nombre", "texto", "dice"), [
    ("x.md", "  ", "vacío"), ("x.pdf", "<!doctype html><p>x", "en Markdown, no en HTML"), ("x.xlsx", "Hola", "ninguna tabla"),
    ("x.csv", "# a\na;b\n# b\na;b", "solo lleva una tabla")])
def test_lo_que_no_vale_lo_explica(tmp_path, nombre, texto, dice):
    with pytest.raises(ErrorHerramienta, match=dice):
        guardar(tmp_path, nombre, texto)
    assert not list(tmp_path.iterdir())


def test_si_esta_abierto_en_otro_programa_queda_el_que_habia(tmp_path, monkeypatch):
    ruta = guardar(tmp_path, "a.md", "uno")

    def no(*_):
        raise PermissionError("en uso")

    monkeypatch.setattr(d.os, "replace", no)
    with pytest.raises(ErrorHerramienta, match="abierto en otro programa"):
        guardar(tmp_path, "a.md", "dos", mios=[str(ruta)])
    assert [p.name for p in tmp_path.iterdir()] == ["a.md"] and ruta.read_text("utf-8") == "uno\n"


def test_lee_excel_con_fechas_y_formulas(tmp_path):
    libro = Workbook()
    for fila in (["Día", "Euros", None], [dt.datetime(2026, 1, 2), 1.5, None], [dt.datetime(2026, 1, 3, 10, 5), 2, "=B2+B3"], [None, None, None]):
        libro.active.append(fila)
    libro.create_sheet("Otra")["B3"] = "solo\nesto"
    libro.save(tmp_path / "x.xlsx")
    assert d.leer(tmp_path / "x.xlsx") == "# Sheet\n| Día | Euros |\n| 02/01/2026 | 1.5 |\n| 03/01/2026 10:05 | 2 | =B2+B3 |\n# Otra\n|  | solo esto |"


@pytest.mark.parametrize(("nombre", "datos", "dice"), [
    ("x.docx", b"no soy un zip", "dañado"), ("x.pdf", b"%PDF-1.4 roto", "dañado|no tiene texto"), ("x.bin", b"\x00\x01", "no es un documento"), ("x.txt", b"  \n", "no tiene texto"),
    ("x.doc", b"viejo", "Office antiguo"), ("x.xlsx", b"PK\x03\x04", "dañado")])
def test_lo_que_no_se_puede_leer_lo_dice(tmp_path, nombre, datos, dice):
    (tmp_path / nombre).write_bytes(datos)
    with pytest.raises(ErrorHerramienta, match=dice):
        d.leer(tmp_path / nombre)


def test_una_bomba_comprimida_no_se_abre(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "MAX_ABIERTO", 1000)
    with zipfile.ZipFile(tmp_path / "x.docx", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"0" * 5000)
    with pytest.raises(ErrorHerramienta, match="ocupa demasiado"):
        d.leer(tmp_path / "x.docx")


def test_lee_textos_de_cualquier_epoca(tmp_path):
    for nombre, datos in (("a.txt", "año €".encode("cp1252")), ("b.txt", "año €".encode("utf-8-sig")), ("c.txt", "año €".encode("utf-16"))):
        (tmp_path / nombre).write_bytes(datos)
        assert d.leer(tmp_path / nombre) == "año €"
    with pytest.raises(ErrorHerramienta, match="No existe"):
        d.leer(tmp_path / "nada.txt")


def test_un_texto_con_caracteres_raros_no_rompe_word(tmp_path):
    assert d.leer(guardar(tmp_path, "x.docx", "Hola\x07 \ud83d mundo \x00")) == "Hola  mundo"
