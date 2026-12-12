"""Tests de las herramientas propias, contra el equipo real (solo consulta y carpetas temporales)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import psutil
import pytest

from jarvis_ext import herramientas
from jarvis_ext.herramientas import aplicaciones, archivos, sistema, terminal

solo_windows = pytest.mark.skipif(os.name != "nt", reason="Windows")


def test_registrar_idempotente():
    from openjarvis.core.registry import ToolRegistry

    nombres = herramientas.registrar()
    assert herramientas.registrar() == nombres
    assert set(nombres) <= set(ToolRegistry.keys())


def test_estado_sistema():
    r = sistema.EstadoSistema().execute()
    assert r.success and "CPU:" in r.content and "RAM:" in r.content and "Disco" in r.content


def test_listar_procesos():
    assert sistema.ListarProcesos().execute(filtro="python").success
    assert "No hay procesos" in sistema.ListarProcesos().execute(filtro="noexiste123").content
    assert len(sistema.ListarProcesos().execute(maximo="3").content.splitlines()) == 3
    assert "% CPU" in sistema.ListarProcesos().execute(orden="cpu", maximo=1).content


@solo_windows
def test_listar_servicios():
    assert "Spooler" in sistema.ListarServicios().execute(filtro="spooler").content
    assert not sistema.ListarServicios().execute().success  # falta el filtro


def test_listar_y_buscar(tmp_path: Path):
    (tmp_path / "sub" / "node_modules").mkdir(parents=True)
    for f in ("Factura enero.PDF", "sub/factura.pdf", "sub/node_modules/factura.pdf", "otro.txt"):
        (tmp_path / f).write_text("x", encoding="utf8")
    lista = archivos.ListarCarpeta().execute(ruta=str(tmp_path)).content
    assert "[carpeta] sub" in lista and "otro.txt" in lista
    assert len(archivos.BuscarArchivos().execute(carpeta=str(tmp_path), patron="*.pdf").content.splitlines()) == 2
    assert len(archivos.BuscarArchivos().execute(carpeta=str(tmp_path), patron="FACTURA").content.splitlines()) == 2
    assert not archivos.ListarCarpeta().execute(ruta=str(tmp_path / "no")).success


def test_mover_no_sobrescribe(tmp_path: Path):
    a, b = tmp_path / "a.txt", tmp_path / "nueva" / "b.txt"
    a.write_text("a", encoding="utf8")
    assert archivos.MoverArchivo().execute(origen=str(a), destino=str(b)).success
    assert b.read_text(encoding="utf8") == "a" and not a.exists()
    a.write_text("otra", encoding="utf8")
    assert not archivos.MoverArchivo().execute(origen=str(a), destino=str(b)).success
    assert b.read_text(encoding="utf8") == "a"


@solo_windows
def test_powershell(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ps = terminal.PowerShell()
    r = ps.execute(orden="Write-Output 'cañón'; (Get-Location).Path", carpeta=str(tmp_path))
    assert r.success and "cañón" in r.content and tmp_path.name in r.content
    assert not ps.execute(orden="exit 3").success
    monkeypatch.setenv("MI_TOKEN", "secreto123")
    assert "secreto123" not in ps.execute(orden="Get-ChildItem env: | Out-String").content


@solo_windows
def test_powershell_corta_el_arbol_entero():
    t = time.monotonic()
    r = terminal.PowerShell().execute(orden="ping -n 47 127.0.0.1", segundos=3)
    assert not r.success and "Cortada" in r.content and time.monotonic() - t < 15
    assert not [p for p in psutil.process_iter(["name", "cmdline"])
                if (p.info["name"] or "").lower() == "ping.exe" and "47" in (p.info["cmdline"] or [])]


def test_abrir_aplicacion(monkeypatch: pytest.MonkeyPatch):
    abiertas: list[str] = []
    monkeypatch.setattr(aplicaciones, "instaladas", lambda: {"Bloc de notas": "Microsoft.Notepad!App"})
    monkeypatch.setattr(os, "startfile", abiertas.append, raising=False)
    assert aplicaciones.AbrirAplicacion().execute(nombre="bloc de notas").success
    assert abiertas == ["shell:AppsFolder\\Microsoft.Notepad!App"]
    r = aplicaciones.AbrirAplicacion().execute(nombre="bloc")
    assert not r.success and "Bloc de notas" in r.content and len(abiertas) == 1


def test_cerrar_protegidos():
    for p in ("explorer.exe", "PYTHON", "bun.exe", "lsass"):
        assert "protegido" in aplicaciones.CerrarAplicacion().execute(proceso=p).content
    assert "no está en ejecución" in aplicaciones.CerrarAplicacion().execute(proceso="noexiste123").content


@solo_windows
def test_aplicaciones_instaladas():
    assert len(aplicaciones.instaladas()) > 5
