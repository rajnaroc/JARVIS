"""Solo modelos locales: sin `nube = true` en jarvis.toml no se puede crear ningún motor de nube.

Hace falta porque OpenJarvis añade solo el catálogo público de NVIDIA, sin clave: sus modelos salían en la
lista, y al elegir uno el mensaje se habría enviado a sus servidores.
"""

from __future__ import annotations

import importlib
from typing import Any

MODULOS = ("cloud", "litellm", "nim")  # si OpenJarvis añade otro, lo dice test_solo_local.py


class NubeDesactivada(RuntimeError):
    """Se ha intentado usar un modelo de fuera de este ordenador."""


def _negar(self: Any, *_: Any, **__: Any) -> None:
    raise NubeDesactivada("JARVIS solo usa modelos locales. Para cambiarlo: [permisos] nube = true en jarvis.toml")


def motores_de_nube() -> list[type]:
    from openjarvis.engine._stubs import InferenceEngine

    clases: dict[str, type] = {}
    for modulo in MODULOS:
        try:
            m = importlib.import_module(f"openjarvis.engine.{modulo}")
        except ImportError:  # falta su paquete: tampoco se puede usar
            continue
        for c in vars(m).values():
            if isinstance(c, type) and issubclass(c, InferenceEngine) and getattr(c, "is_cloud", False):
                clases[f"{c.__module__}.{c.__qualname__}"] = c
    return list(clases.values())


def instalar() -> None:
    for clase in motores_de_nube():
        clase.__init__ = _negar  # type: ignore[misc]
