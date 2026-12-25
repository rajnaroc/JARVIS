"""Para todos los tests."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

# Antes de importar nada: OpenJarvis calcula sus carpetas al importarse, y los tests no escriben en las tuyas.
_VOCES = Path(os.environ.get("OPENJARVIS_HOME") or Path.home() / ".openjarvis") / "voz"
_CASA = tempfile.TemporaryDirectory(prefix="jarvis-tests-", ignore_cleanup_errors=True)
os.environ["OPENJARVIS_HOME"] = _CASA.name

from jarvis_ext import piper  # noqa: E402

piper.carpeta_voces = lambda: _VOCES  # las voces descargadas solo se leen


@pytest.fixture(autouse=True)
def sin_copias_de_verdad(monkeypatch):
    """Que ningún test deje copias de seguridad en el disco del usuario."""
    from jarvis_ext import copias

    monkeypatch.setattr(copias.Vigilante, "start", lambda self: None)
    original = copias.si_toca
    monkeypatch.setattr(copias, "si_toca", lambda cfg: None if cfg.carpeta.startswith("D:") else original(cfg))
