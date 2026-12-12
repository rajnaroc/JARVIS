"""Base común de las herramientas de JARVIS."""

from __future__ import annotations

from typing import Any, Optional

from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec


class Herramienta(BaseTool):
    """Herramienta declarada con atributos: cada clase pone los suyos y `hacer()`."""

    tool_id = ""
    descripcion = ""
    parametros: dict[str, dict[str, Any]] = {}
    obligatorios: tuple[str, ...] = ()
    confirmar = False
    espera_s = 30.0
    capacidades: tuple[str, ...] = ()

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=self.descripcion,
            parameters={"type": "object", "properties": self.parametros, "required": list(self.obligatorios)},
            category="jarvis",
            requires_confirmation=self.confirmar,
            timeout_seconds=self.espera_s,
            required_capabilities=list(self.capacidades),
        )

    def execute(self, **params: Any) -> ToolResult:
        faltan = [p for p in self.obligatorios if params.get(p) in (None, "")]
        if faltan:
            return self._resultado(f"Faltan argumentos: {', '.join(faltan)}", False)
        try:
            return self._resultado(self.hacer(**{k: v for k, v in params.items() if k in self.parametros}), True)
        except ErrorHerramienta as exc:
            return self._resultado(str(exc), False)

    def hacer(self, **params: Any) -> str:
        raise NotImplementedError

    def _resultado(self, texto: str, bien: bool) -> ToolResult:
        return ToolResult(tool_name=self.tool_id, content=texto, success=bien)


class ErrorHerramienta(Exception):
    """Fallo esperable: su texto se le da al modelo."""


def entero(valor: Any, defecto: int, minimo: int, maximo: int) -> int:
    """Entero acotado; los modelos a veces mandan textos o valores disparatados."""
    try:
        n = int(valor) if valor is not None else defecto
    except (TypeError, ValueError):
        n = defecto
    return max(minimo, min(maximo, n))


def gb(n: Optional[float]) -> str:
    return f"{(n or 0) / 1024**3:.1f} GB"
