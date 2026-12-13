"""Ningún motor de nube se puede crear si no se pide en jarvis.toml."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis_ext import config, solo_local


@pytest.fixture
def cerrado(monkeypatch):
    clases = solo_local.motores_de_nube()
    for c in clases:
        monkeypatch.setattr(c, "__init__", c.__init__)
    solo_local.instalar()
    return clases


def test_conoce_todos_los_motores_de_nube() -> None:
    import openjarvis.engine as motores

    con_nube = {f.stem for f in Path(motores.__file__).parent.glob("*.py") if "is_cloud = True" in f.read_text("utf8")}
    assert con_nube == set(solo_local.MODULOS)


def test_no_se_pueden_crear(cerrado) -> None:
    assert len(cerrado) >= 2
    for clase in cerrado:
        with pytest.raises(solo_local.NubeDesactivada):
            clase()


def test_openjarvis_no_los_encuentra_ni_con_claves(cerrado, monkeypatch) -> None:
    from openjarvis.core.config import load_config
    from openjarvis.engine._discovery import discover_engines

    for clave in ("OPENAI_API_KEY", "NVIDIA_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(clave, "de-prueba")
    assert not [k for k, m in discover_engines(load_config()) if getattr(m, "is_cloud", False)]


def test_cerrado_de_fabrica() -> None:
    assert config.PermisosConfig().nube is False
