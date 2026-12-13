"""Para todos los tests."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def sin_copias_de_verdad(monkeypatch):
    """Que ningún test deje copias de seguridad en el disco del usuario."""
    from jarvis_ext import copias

    monkeypatch.setattr(copias.Vigilante, "start", lambda self: None)
    original = copias.si_toca
    monkeypatch.setattr(copias, "si_toca", lambda cfg: None if cfg.carpeta.startswith("D:") else original(cfg))
