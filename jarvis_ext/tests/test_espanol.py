"""Textos del servidor en español."""

from __future__ import annotations

import pytest

from jarvis_ext import espanol, herramientas


@pytest.fixture
def instalado(monkeypatch):
    from openjarvis.agents.manager import AgentManager
    from openjarvis.server import agent_manager_routes as rutas

    monkeypatch.setattr(rutas, "build_tools_list", rutas.build_tools_list)
    monkeypatch.setattr(AgentManager, "list_templates", staticmethod(AgentManager.list_templates))
    herramientas.registrar()
    originales = {h["name"]: h["description"] for h in rutas.build_tools_list()}
    espanol.instalar()
    return rutas, AgentManager, originales


def test_no_queda_ninguna_herramienta_en_ingles(instalado) -> None:
    rutas, _, originales = instalado
    iguales = {h["name"] for h in rutas.build_tools_list() if h["description"] == originales[h["name"]]}
    assert iguales <= {"estado_sistema", "listar_procesos", "listar_servicios", "comprobar_conexion", "listar_carpeta",
                       "buscar_archivos", "mover_archivo", "listar_aplicaciones", "abrir_aplicacion",
                       "cerrar_aplicacion", "powershell",
                       "programar_tarea", "recordar", "listar_tareas", "cancelar_tarea",
                       "buscar_correo", "leer_correo", "ver_calendario", "ver_pantalla", "musica", "volumen",
                       "programar"}


def test_plantillas_en_espanol_y_contestan_en_espanol(instalado) -> None:
    _, gestor, _ = instalado
    propias = [t for t in gestor.list_templates() if t["source"] == "built-in"]
    assert {t["id"] for t in propias} == set(espanol.PLANTILLAS)  # si OpenJarvis añade otra, salta aquí
    for t in propias:
        assert t["name"] == espanol.PLANTILLAS[t["id"]][0]
        assert (t.get("system_prompt") or t["system_prompt_template"]).endswith(espanol.REGLA)


def test_plantilla_del_usuario_no_se_toca() -> None:
    mia = {"id": "code_reviewer", "name": "Mine", "source": "user", "system_prompt": "x"}
    assert espanol.traducir_plantilla(mia) is mia


def test_fuentes_y_pistas_en_espanol(instalado) -> None:
    from openjarvis.connectors.oauth import OAUTH_PROVIDERS
    from openjarvis.core.registry import ConnectorRegistry

    assert ConnectorRegistry.get("weather").display_name == "El tiempo"
    assert {c: p.setup_hint for c, p in OAUTH_PROVIDERS.items()} == espanol.PISTAS_OAUTH
