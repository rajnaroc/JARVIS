"""El modelo dijo «archivo creado» con la acción denegada (13-dic-2026). No puede volver a pasar sin que se note."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from openjarvis.core.types import ToolResult

from jarvis_ext import config, honestidad, permisos


def r(nombre: str, bien: bool, motivo: str = "") -> ToolResult:
    return ToolResult(tool_name=nombre, content="x", success=bien, metadata={"jarvis_motivo": motivo} if motivo else {})


def test_nota() -> None:
    assert honestidad.nota([]) == ""
    assert honestidad.nota([r("file_write", True), r("web_search", False)]) == ""  # fallar al buscar no es una acción
    assert "`file_write`: denegado" in honestidad.nota([r("file_write", False, "denegado")])
    assert honestidad.nota([r("file_write", False), r("file_write", True)]) == ""  # lo repitió y salió
    assert "powershell" in honestidad.nota([r("powershell", True), r("powershell", False)])


def test_las_acciones_existen() -> None:
    from jarvis_ext import herramientas
    import openjarvis.tools  # noqa: F401
    from openjarvis.core.registry import ToolRegistry

    herramientas.registrar()
    assert {"file_write", "apply_patch", "mover_archivo", "powershell", "programar_tarea", "git_commit"} <= honestidad.ACCIONES
    activas = set(config.cargar().permisos.herramientas)
    assert honestidad.ACCIONES & activas <= set(ToolRegistry.keys())


class Motor:
    """Un modelo que pide escribir y luego miente."""

    engine_id = "falso"

    def __init__(self, ruta: str) -> None:
        self.ruta, self.vistos = ruta, []

    def generate(self, messages, **_):
        self.vistos = messages
        uso = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
        if messages[-1].role.value == "tool":
            return {"content": "Archivo creado correctamente.", "usage": uso, "finish_reason": "stop"}
        return {"content": "", "usage": uso, "finish_reason": "tool_calls", "tool_calls": [
            {"id": "1", "name": "file_write", "arguments": json.dumps({"path": self.ruta, "content": "hola"})}]}


@pytest.mark.parametrize(("ruta", "espera"), [
    (r"Documentos\a.txt", "ruta absoluta"), (r"C:\Windows\a.txt", "fuera"), (None, "no has dado permiso")])
def test_si_miente_se_ve(tmp_path, ruta, espera) -> None:
    from openjarvis.agents.orchestrator import OrchestratorAgent
    from openjarvis.tools.file_write import FileWriteTool

    cfg = config.JarvisConfig()
    cfg.permisos.rutas_escritura = [str(tmp_path)]
    motor = Motor(ruta or str(tmp_path / "a.txt"))
    permisos.instalar(permisos.Control(permisos.Politica(cfg), SimpleNamespace(confirmar=lambda *_: False),
                                       SimpleNamespace(anotar=lambda *_: None)))
    honestidad.instalar()
    honestidad.instalar()
    try:
        contenido = OrchestratorAgent(motor, "m", tools=[FileWriteTool()]).run("crea a.txt").content
    finally:
        honestidad.desinstalar()
        permisos.desinstalar()
    assert contenido.startswith("Archivo creado") and contenido.count(honestidad.AVISO) == 1 and espera in contenido
    assert not (tmp_path / "a.txt").exists()


def test_ruta_incompleta_dice_la_buena() -> None:
    """Con «Documentos\\x» el modelo tiene que saber cuál es la ruta, no rendirse."""
    with pytest.raises(permisos.RutaRelativa) as e:
        permisos.resolver(r"Documentos\a\b.txt")
    assert str(Path.home() / "Documents" / "a" / "b.txt") in str(e.value)
    with pytest.raises(permisos.RutaRelativa) as e:
        permisos.resolver(str(Path.home() / "Documentos" / "a.txt"))
    assert str(Path.home() / "Documents" / "a.txt") in str(e.value)
    with pytest.raises(permisos.RutaRelativa):
        permisos.resolver("notas.txt")
    d = permisos.Politica(config.cargar()).decidir("file_write", {"path": r"Documentos\a.txt", "content": ""})
    assert d.veredicto is permisos.Veredicto.DENEGAR and d.corregible
    d = permisos.Politica(config.cargar()).decidir("file_write", {"path": r"C:\Windows\a.txt", "content": ""})
    assert not d.corregible
