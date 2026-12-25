"""Tests de las rutas de la web de JARVIS."""

from __future__ import annotations

import types
from pathlib import Path

import psutil
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openjarvis.memory.store import LocalFactStore
from openjarvis.security.audit import AuditLogger
from openjarvis.server import app as modulo_app

from jarvis_ext import config as jconfig, remoto
from jarvis_ext import automatizacion, pausa, permisos, recordatorios, web


@pytest.fixture
def almacen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LocalFactStore:
    a = LocalFactStore(tmp_path / "f.jsonl")
    monkeypatch.setattr("openjarvis.cli.memory_cmd._get_fact_store", lambda: LocalFactStore(tmp_path / "f.jsonl"))
    return a


@pytest.fixture
def cliente(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """App mínima con el «atrapalotodo» de la web, como la de OpenJarvis."""
    def create_app() -> FastAPI:
        app = FastAPI()

        @app.get("/{full_path:path}")
        def spa(full_path: str):
            return "web"
        return app

    monkeypatch.setattr(modulo_app, "create_app", create_app)
    monkeypatch.setattr(web, "modelos_cargados", lambda host: None)
    cfg = jconfig.JarvisConfig()
    cfg.pausa.franky_datos = str(tmp_path)
    cfg.pausa.tarea = ""
    dispositivos = remoto.Dispositivos(tmp_path / "dispositivos.db")
    web.instalar(pausa.Guardia(cfg), dispositivos, frozenset)
    web.instalar(pausa.Guardia(cfg), dispositivos, frozenset)  # idempotente
    app = modulo_app.create_app()
    assert sum(getattr(r, "path", "") == "/v1/jarvis/estado" for r in app.router.routes) <= 1
    return TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 5))


def test_estado_real(cliente):
    d = cliente.get("/v1/jarvis/estado").json()
    assert d["ram"]["total"] == psutil.virtual_memory().total
    assert 0 <= d["cpu"]["uso"] <= 100 and d["discos"]
    assert d["modelos"] is None  # Ollama sin responder no es «ningún modelo»
    assert d["pausa"]["activa"] is False


def test_la_web_sigue_respondiendo_al_resto(cliente):
    assert cliente.get("/ajustes").json() == "web"


def test_otro_host_rechazado(cliente):
    assert cliente.get("/v1/jarvis/estado", headers={"host": "malo.example"}).status_code == 400
    assert cliente.get("/v1/jarvis/estado", headers={"host": "localhost:8000"}).status_code == 200


def test_olvidar_un_recuerdo(cliente, almacen):
    for t in ("uno", "dos", "tres"):
        almacen.add(t)
    lista = cliente.get("/v1/jarvis/recuerdos").json()["recuerdos"]
    assert [r["texto"] for r in lista] == ["tres", "dos", "uno"]
    assert cliente.delete(f"/v1/jarvis/recuerdos/{lista[1]['id']}").status_code == 200
    assert [f.text for f in almacen.list()] == ["uno", "tres"]
    assert cliente.delete(f"/v1/jarvis/recuerdos/{lista[1]['id']}").status_code == 404
    assert almacen.count() == 2


def test_ordenes_y_recordatorios(cliente, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(automatizacion.Planificador, "registro", automatizacion.Registro(tmp_path / "t.db"), raising=False)
    assert cliente.get("/v1/jarvis/tareas").json()["recordatorios"] == []
    assert cliente.delete("/v1/jarvis/recordatorios/x").status_code == 404  # aún no hay dónde guardarlos
    r = recordatorios.Recordatorios(tmp_path / "r.db", lambda *_: True)
    monkeypatch.setattr(recordatorios, "_activos", r)
    try:
        def orden(texto: str):
            return cliente.post("/v1/jarvis/orden", json={"texto": texto}).json()["respuesta"]

        assert "Sacar la pizza" in orden("Recuérdame en 10 minutos sacar la pizza")
        assert orden("¿Quién pintó Las Meninas?") is None  # eso lo contesta el modelo
        uno, = cliente.get("/v1/jarvis/tareas").json()["recordatorios"]
        assert uno["tipo"] == "una_vez" and "pizza" in uno["que"]
        assert cliente.delete(f"/v1/jarvis/recordatorios/{uno['id']}").json() == {"borrado": uno["id"]}
        assert cliente.delete(f"/v1/jarvis/recordatorios/{uno['id']}").status_code == 404
    finally:
        r.cerrar()


def test_auditoria(tmp_path: Path):
    a = permisos.Auditoria(tmp_path / "audit.db")
    a.anotar("powershell", {"orden": "dir"}, "rechazado: x")
    a.anotar("file_read", {"path": "a"}, "autorizado: permitir")
    r = web.leer_auditoria(AuditLogger(tmp_path / "audit.db"), 10)
    assert r["integro"] and [e["herramienta"] for e in r["eventos"]] == ["file_read", "powershell"]
    assert len(web.leer_auditoria(AuditLogger(tmp_path / "audit.db"), 1)["eventos"]) == 1


def test_modelos_cargados_sin_ollama():
    assert web.modelos_cargados("http://127.0.0.1:9") is None


def test_create_app_de_openjarvis_existe():
    assert isinstance(modulo_app.create_app, types.FunctionType)
