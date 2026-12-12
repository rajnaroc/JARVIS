"""Configuración propia de JARVIS (JARVIS/config/jarvis.toml).

La configuración de OpenJarvis sigue en ~/.openjarvis/config.toml; aquí solo va
lo que OpenJarvis no tiene (pausa por FrankyCoach, rutas del proyecto...).
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

# src/jarvis_ext/config.py -> parents[3] = carpeta JARVIS
RAIZ_POR_DEFECTO = Path(__file__).resolve().parents[3]


def raiz() -> Path:
    """Carpeta del proyecto JARVIS (JARVIS_HOME la cambia)."""
    return Path(os.environ.get("JARVIS_HOME") or RAIZ_POR_DEFECTO)


@dataclass(slots=True)
class PausaConfig:
    """Pausa de JARVIS mientras FrankyCoach entrena con la GPU."""

    activa: bool = True
    # datos-motor de FrankyCoach: ahí deja en-marcha.json con el pid de la noche
    franky_datos: str = r"C:\Users\Usuario\Desktop\Proyectos\OnePieceTCG-Bot\datos-motor"
    # tarea del Programador de tareas de Windows ("" = no mirarla)
    tarea: str = "FrankyCoach diario"
    # cada cuántos segundos mira el vigilante y cuánto vale la respuesta cacheada
    intervalo_s: float = 60.0
    cache_s: float = 15.0
    ollama_host: str = "http://127.0.0.1:11434"


@dataclass(slots=True)
class JarvisConfig:
    pausa: PausaConfig = field(default_factory=PausaConfig)

    @property
    def fichero_pausa_manual(self) -> Path:
        """Si existe JARVIS/PAUSA.txt, JARVIS no usa el modelo local."""
        return raiz() / "PAUSA.txt"


def cargar(ruta: Path | None = None) -> JarvisConfig:
    """Lee jarvis.toml; si no existe, valores por defecto."""
    ruta = ruta or raiz() / "config" / "jarvis.toml"
    cfg = JarvisConfig()
    if not ruta.exists():
        return cfg
    with open(ruta, "rb") as fh:
        datos = tomllib.load(fh)
    for clave, valor in datos.get("pausa", {}).items():
        if not hasattr(cfg.pausa, clave):
            raise ValueError(f"{ruta}: clave desconocida en [pausa]: {clave}")
        setattr(cfg.pausa, clave, valor)
    return cfg
