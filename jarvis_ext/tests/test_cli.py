"""Tests del lanzador jarvisx (instalación de identidad y config)."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis_ext import cli


def test_instalar_copia_y_guarda_bak(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    raiz = tmp_path / "JARVIS"
    (raiz / "config").mkdir(parents=True)
    (raiz / "config" / "config.toml").write_text("[engine]\ndefault='ollama'\n", encoding="utf8")
    monkeypatch.setenv("JARVIS_HOME", str(raiz))
    destino = tmp_path / ".openjarvis"
    destino.mkdir()
    (destino / "config.toml").write_text("viejo", encoding="utf8")

    escritos = cli.instalar_ficheros(destino)

    assert {p.name for p in escritos} == {"SOUL.md", "config.toml"}
    assert "JARVIS" in (destino / "SOUL.md").read_text(encoding="utf8")
    assert (destino / "config.toml.bak").read_text(encoding="utf8") == "viejo"
    assert cli.instalar_ficheros(destino) == []  # sin cambios: no reescribe


def test_soul_cabe_en_el_limite_de_openjarvis():
    from openjarvis.core.config import SystemPromptConfig

    texto = (cli.PERSONA / "SOUL.md").read_text(encoding="utf8")
    assert len(texto) <= SystemPromptConfig().soul_max_chars


def test_config_maestra_carga_en_openjarvis(monkeypatch: pytest.MonkeyPatch):
    from openjarvis.core.config import load_config

    from jarvis_ext import config as jconfig

    cfg = load_config(jconfig.RAIZ_POR_DEFECTO / "config" / "config.toml")
    assert cfg.engine.default == "ollama"
    assert cfg.agent.default_agent == "orchestrator"
    assert cfg.memory.enabled is True
    assert cfg.sessions.enabled is True
    assert cfg.server.host == "127.0.0.1"
    assert cfg.analytics.enabled is False
    assert cfg.agent.default_system_prompt.startswith("Eres JARVIS")
