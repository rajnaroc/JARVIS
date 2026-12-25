"""Programar, pedido desde el chat o por voz, y su arranque dentro del servidor de JARVIS."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openjarvis.server import app as modulo_app

from jarvis_ext import automatizacion, config, ordenes, pausa, permisos, remoto, web
from jarvis_ext.herramientas.programar import Programar
from jarvis_ext.programar import encargos, rutas


class Falso:
    """Un taller que solo apunta lo que se le pide."""

    def __init__(self, raiz: Path, *nombres: str) -> None:
        self.raiz, self.pedido, self.error = raiz, [], ""
        for n in nombres:
            (raiz / n).mkdir()

    def proyectos(self) -> list[dict[str, Any]]:
        return [{"nombre": p.name} for p in self.raiz.iterdir()]

    def nuevo(self, proyecto: str, pedido: str, *, crear: bool = False) -> Any:
        if self.error:
            raise encargos.ErrorProgramar(self.error)
        self.pedido.append((proyecto, pedido, crear))
        return SimpleNamespace(id="abc123", proyecto=proyecto)


@pytest.fixture
def taller(tmp_path):
    t = Falso(tmp_path, "tienda", "tienda online", "Web-Madre")
    encargos.instalar(t)
    yield t
    encargos.instalar(None)


@pytest.mark.parametrize("texto", [
    "Hazme una web para mi tienda de cartas", "Jarvis, créame una página web de recetas, por favor", "quiero que me hagas una app para apuntar gastos",
    "desarrolla un juego de la serpiente", "programa un script para renombrar fotos", "crea un bot de Discord que salude",
    "hazme un programa que ordene mis descargas", "Haz una pequeña aplicación de notas", "diseña una landing para un gimnasio",
    "Hazme una web de recetas. " + "Con buscador, fotos y categorías. " * 30,
])
def test_entiende_que_quieres_algo_nuevo(texto) -> None:
    o = ordenes.interpretar(texto)
    assert o is not None and o.herramienta == "programar" and "Jarvis" not in o.argumentos["pedido"] and "por favor" not in o.argumentos["pedido"]


@pytest.mark.parametrize("texto", [
    "Hazme un programa de entrenamiento", "crea un juego de palabras con mi nombre", "¿Cómo se hace una web?", "¿Cuánto cuesta una app?",
    "hazme un resumen de esta web", "haz una lista de aplicaciones de notas", "programa una alarma", "crea un guion para un vídeo",
    "hazme un script para un vídeo de YouTube", "¿Puedo hacer una web gratis?", "Escribe un cuento sobre una app", "quiero una aplicación de la ley",
    "x" * 5000,
])
def test_ante_la_duda_contesta_el_modelo(texto) -> None:
    o = ordenes.interpretar(texto)
    assert o is None or o.herramienta != "programar"


def test_algo_nuevo_desde_el_chat(taller) -> None:
    dice = ordenes.atender("Hazme una web para mi tienda de cartas")
    assert taller.pedido == [("web-tienda-cartas", "Hazme una web para mi tienda de cartas", True)]
    assert "(/programar?encargo=abc123)" in dice and "No cambio nada" in dice


def test_en_un_proyecto_que_ya_existe(taller) -> None:
    ordenes.atender("En el proyecto tienda online, pon el fondo azul y no toques el menú")
    ordenes.atender("en mi proyecto web-madre: arregla el pie de página")
    assert taller.pedido == [("tienda online", "pon el fondo azul y no toques el menú", False), ("Web-Madre", "arregla el pie de página", False)]


@pytest.mark.parametrize("texto", [
    "en el proyecto tienda, ¿qué hace app.js?", "En el proyecto tienda cuántas páginas hay", "en el proyecto tienda", "en mi proyecto de fin de grado pon azul",
    "en el proyecto tiendas pon azul",
])
def test_una_pregunta_o_un_proyecto_que_no_existe_no_empiezan_nada(taller, texto) -> None:
    assert ordenes.atender(texto) is None and taller.pedido == []


def test_dice_por_que_no_puede(taller) -> None:
    taller.error = "Ya estoy trabajando en «x»"
    assert ordenes.atender("hazme una web de recetas") == "No puedo empezar con eso: Ya estoy trabajando en «x»"
    r = Programar().execute(proyecto="tienda", pedido="algo")
    assert not r.success and "No se ha empezado nada: Ya estoy" in r.content


def test_sin_taller_contesta_el_modelo() -> None:
    encargos.instalar(None)
    assert ordenes.atender("hazme una web de recetas") is None
    assert not Programar().execute(proyecto="x", pedido="y").success


@pytest.mark.parametrize(("pedido", "nombre"), [
    ("Hazme una web para mi tienda de cartas", "web-tienda-cartas"), ("créame una app", "app"), ("", "proyecto"), ("nul", "nul-2"), ("Quiero una tienda", "tienda-2"),
])
def test_nombre_para_la_carpeta(taller, pedido, nombre) -> None:
    assert encargos.nombre_libre(taller, pedido) == nombre


def test_las_que_usa_opencode_no_se_quedan_esperando_un_permiso() -> None:
    """Las que no están clasificadas preguntan, y esa pregunta no saldría en la página del encargo."""
    politica = permisos.Politica(config.cargar())
    assert [h.tool_id for h in rutas.SUYAS if politica.decidir(h.tool_id, {}).veredicto is not permisos.Veredicto.PERMITIR] == []


def test_la_herramienta_del_modelo_pide_permiso(taller) -> None:
    args = {"proyecto": "tienda", "pedido": "cambia el color"}
    d = permisos.Politica(config.cargar()).decidir("programar", args)
    assert d.veredicto is permisos.Veredicto.CONFIRMAR and "gratis de Internet" in d.motivo
    assert permisos.describir("programar", args) == "preparar el plan para programar en «tienda»: cambia el color"
    r = Programar().execute(**args)
    assert r.success and "Todavía no se ha cambiado nada" in r.content and taller.pedido == [("tienda", "cambia el color", False)]
    Programar().execute(proyecto="algo nuevo", pedido="una web")
    assert taller.pedido[-1] == ("algo nuevo", "una web", True)


@pytest.fixture
def servidor(monkeypatch, tmp_path):
    """La app mínima de OpenJarvis con las rutas de JARVIS, como en cli.preparar."""
    monkeypatch.setattr("openjarvis.core.paths.get_config_dir", lambda: tmp_path)

    def abrir(**cfg: Any) -> TestClient:
        monkeypatch.setattr(modulo_app, "create_app", FastAPI)
        c = config.JarvisConfig()
        c.pausa.tarea, c.pausa.franky_datos = "", str(tmp_path / "proyectos" / "franky" / "datos")
        web.instalar(pausa.Guardia(c), remoto.Dispositivos(tmp_path / "d.db"), frozenset, programar_cfg=config.ProgramarConfig(**cfg))
        return TestClient(modulo_app.create_app(), base_url="http://127.0.0.1:8000", client=("127.0.0.1", 5))

    yield abrir
    encargos.instalar(None)


def test_desactivado_lo_dice(servidor, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(automatizacion.Planificador, "registro", automatizacion.Registro(tmp_path / "t.db"), raising=False)
    c = servidor()
    assert c.get("/v1/jarvis/programar").json() == {"activo": False, "problema": "Está desactivado ([programar] activo en jarvis.toml)"}
    assert encargos.actual() is None and c.get("/v1/jarvis/tareas").json()["programando"] is False


def test_arranca_con_el_servidor(servidor, tmp_path) -> None:
    (tmp_path / "proyectos" / "franky").mkdir(parents=True)
    c = servidor(activo=True, carpeta=str(tmp_path / "proyectos"))
    d = c.get("/v1/jarvis/programar").json()
    assert d["activo"] and [p["nombre"] for p in d["proyectos"]] == ["franky"] and d["en_el_pc"] and d["encargos"] == []
    assert "FreeLLMAPI" in d["problema"]  # sin él no hay modelos, y lo dice antes de que lo pidas
    r = c.post("/v1/jarvis/programar", json={"proyecto": "nueva", "pedido": "una web", "crear": True})
    assert r.status_code == 409 and r.json()["detail"] == d["problema"] and not (tmp_path / "proyectos" / "nueva").exists()
    assert "No puedo empezar" in c.post("/v1/jarvis/orden", json={"texto": "hazme una web de recetas"}).json()["respuesta"]
    assert encargos.actual().api == "http://127.0.0.1:8000/v1/jarvis/programar"
