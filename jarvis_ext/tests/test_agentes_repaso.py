"""Agentes: qué frases dan por hecho algo, y qué totales no salen de ninguna cuenta."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from jarvis_ext.agentes import repaso

GUARDAR, MOVER, OTRAS = (falta for _, _, falta in repaso.DICHOS)


def puesto(tmp_path, *hechas):
    return SimpleNamespace(testigo=SimpleNamespace(pedido=""), perfil=SimpleNamespace(propia=tmp_path), hechas=set(hechas))


@pytest.mark.parametrize(("texto", "falta"), [
    ("He guardado un Excel llamado `Facturas.xlsx` con todo.", GUARDAR), ("Queda guardado en tu carpeta.", GUARDAR), ("Se ha creado el archivo `a.docx`", GUARDAR),
    ("He creado `Facturas.xlsx` con los datos", GUARDAR), ("Te he hecho una tabla en Excel", GUARDAR), ("Hemos generado un PDF", GUARDAR),
    ("He movido los 3 archivos a Facturas", MOVER), ("He ordenado tus facturas en carpetas", MOVER), ("he renombrado las fotos", MOVER),
    ("Ya te he enviado el correo", OTRAS), ("He reservado mesa para dos", OTRAS), ("He eliminado la carpeta vacía", OTRAS),
    ("No he guardado ningún documento.", ""), ("Todavía no se ha creado el archivo", ""), ("No te lo he guardado", ""), ("He preparado un resumen del documento", ""),
    ("He ordenado las facturas por fecha", ""), ("Se han enviado 3 satélites; la empresa ha comprado otra", ""), ("El archivo está guardado en Documentos", ""),
    ("He hecho la búsqueda en la web oficial.\nEl documento es de 2025", ""), ("¿Quieres que lo guarde en un Excel?", "")])
def test_lo_que_da_por_hecho(tmp_path, texto, falta):
    assert repaso.sin_hacer(texto, puesto(tmp_path)) == ([falta] if falta else [])
    assert repaso.sin_hacer(texto, puesto(tmp_path, "guardar_documento", "ordenar_archivos", "powershell")) == []


@pytest.mark.parametrize(("texto", "leido", "sueltos"), [
    ("Total: **80,93 €**", ["31,20 € y 48,73 €"], ["80,93"]), ("| Total | 79,93 € |", ["79.93"], []), ("el total es 79,93 €", ["79.93000000000001"], []),
    ("Total 1.500 euros", ["Suma: 1.500,00 €"], []), ("Total: $1,234.56", ["1234.56"], []), ("En total, 5 facturas y 3 recibos", [], []),
    ("Cuesta 30 €", [], []), ("Total 5 €", ["010.200.300 y 0.5 y 1..2 y 192.168.100.200"], ["5"])])
def test_los_totales_que_no_salen_de_nada(texto, leido, sueltos):
    assert repaso.totales_sueltos(texto, leido) == sueltos
