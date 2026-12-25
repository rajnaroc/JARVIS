"""Qué es cada agente: lo que le has encargado, con qué piensa, qué puede usar y qué carpetas ve.

Va guardado en la configuración del agente de OpenJarvis. Uno sin `cerebro` es de los de antes y sigue funcionando igual que siempre.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jarvis_ext.config import JarvisConfig
from jarvis_ext.permisos import RutaNoValida, dentro, resolver

INTERNET, PC = "internet", "pc"
SIN_NOVEDAD = "SIN NOVEDAD"  # lo que contesta el que se repite solo cuando no hay nada nuevo
# Lo que se puede marcar en la página, y con qué cerebro. Leer y guardar documentos lo tienen todos.
USOS: dict[str, tuple[str, ...]] = {
    "web": (INTERNET, PC),
    "equipo": (INTERNET,),  # el modelo de este PC piensa de uno en uno
    "mover": (INTERNET, PC),
    "ordenes": (INTERNET, PC),
    "correo": (PC,),  # lo leería un modelo de Internet, que puede guardarlo
}


@dataclass(frozen=True, slots=True)
class Perfil:
    id: str
    nombre: str
    encargo: str
    cerebro: str
    usa: frozenset[str]
    carpetas: tuple[Path, ...]  # las tuyas que le has marcado y que JARVIS puede leer
    propia: Path

    @property
    def de_internet(self) -> bool:
        return self.cerebro == INTERNET

    def completar(self, ruta: Any) -> str:
        """Un nombre a secas es de su propia carpeta."""
        ruta = str(ruta or "").strip()
        return ruta if not ruta or Path(ruta).is_absolute() or ruta[0] in "\\/~" else str(self.propia / ruta)


def es_nuevo(agente: dict[str, Any]) -> bool:
    return (agente.get("config") or {}).get("cerebro") in (INTERNET, PC)


def sin_grafica(agente: dict[str, Any]) -> bool:
    """Piensa con modelos de Internet: no espera a la gráfica ni para cuando entrena FrankyCoach."""
    return (agente.get("config") or {}).get("cerebro") == INTERNET


def sin_novedad(texto: str) -> bool:
    return len(texto) < 200 and texto.strip(" .*_\n").casefold().startswith(SIN_NOVEDAD.casefold())


def leer(agente: dict[str, Any], cfg: JarvisConfig) -> Perfil:
    c = agente["config"]
    cerebro = c["cerebro"]
    return Perfil(
        id=agente["id"], nombre=agente["name"], encargo=str(c.get("instruction") or ""), cerebro=cerebro,
        usa=frozenset(u for u in c.get("usa") or [] if cerebro in USOS.get(u, ())),
        # La que vigila tiene que poder leerla (vigias.py).
        carpetas=tuple(dict.fromkeys(validas([*(c.get("carpetas") or []), *([c.get("schedule_value")] if c.get("schedule_type") == "carpeta" else [])], cfg))),
        propia=propia(str(c.get("propia") or agente["id"]), cfg))


def propia(nombre: str, cfg: JarvisConfig) -> Path:
    return Path(cfg.agentes.carpeta).expanduser() / Path(nombre).name


def validas(rutas: list[Any], cfg: JarvisConfig) -> list[Path]:
    """Las que existen y JARVIS puede leer. Una carpeta marcada hace tiempo puede haber dejado de estar autorizada."""
    autorizadas = [Path(r).expanduser().resolve() for r in [*cfg.permisos.rutas_lectura, *cfg.permisos.rutas_escritura]]
    salida = []
    for r in rutas:
        try:
            p = resolver(r)
        except RutaNoValida:
            continue
        if p.is_dir() and dentro(p, autorizadas):
            salida.append(p)
    return salida
