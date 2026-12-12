"""Lanzador `jarvisx`: prepara las extensiones de JARVIS y arranca la CLI de OpenJarvis.

    jarvisx instalar      copia la identidad (SOUL.md) y la config a ~/.openjarvis
    jarvisx pausa         dice si JARVIS está en pausa y por qué
    jarvisx <otra cosa>   igual que `jarvis <otra cosa>` (chat, ask, serve, doctor...),
                          pero con el motor Ollama protegido por la pausa de FrankyCoach
"""

from __future__ import annotations

import logging
import shutil
import sys
from pathlib import Path

from jarvis_ext import config as jconfig
from jarvis_ext import pausa

PERSONA = Path(__file__).parent / "persona"


def instalar_ficheros(destino: Path | None = None) -> list[Path]:
    """Copia SOUL.md y config.toml de JARVIS a la carpeta de OpenJarvis. Guarda copia .bak si cambian."""
    from openjarvis.core.paths import get_config_dir

    destino = destino or get_config_dir()
    destino.mkdir(parents=True, exist_ok=True)
    pares = [
        (PERSONA / "SOUL.md", destino / "SOUL.md"),
        (jconfig.raiz() / "config" / "config.toml", destino / "config.toml"),
    ]
    escritos = []
    for origen, final in pares:
        if not origen.exists():
            continue
        if final.exists():
            if final.read_bytes() == origen.read_bytes():
                continue
            shutil.copy2(final, final.with_name(final.name + ".bak"))
        shutil.copy2(origen, final)
        escritos.append(final)
    return escritos


def preparar(cfg: jconfig.JarvisConfig | None = None) -> pausa.Guardia:
    """Instala la guardia en el motor Ollama y arranca el vigilante."""
    guardia = pausa.Guardia(cfg or jconfig.cargar())
    pausa.instalar(guardia)
    pausa.Vigilante(guardia).start()
    return guardia


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    registro = logging.getLogger("jarvis_ext")  # solo lo nuestro: no cambia el registro de OpenJarvis
    if not registro.handlers:
        h = logging.StreamHandler()
        h.setFormatter(logging.Formatter("%(asctime)s jarvis: %(message)s", "%H:%M:%S"))
        registro.addHandler(h)
        registro.setLevel(logging.INFO)
        registro.propagate = False
    if argv[:1] == ["instalar"]:
        escritos = instalar_ficheros()
        print("\n".join(f"escrito {p}" for p in escritos) or "nada que cambiar")
        return
    if argv[:1] == ["pausa"]:
        e = pausa.Guardia(jconfig.cargar()).estado(fresco=True)
        print(f"en pausa: {e.motivo}" if e.pausada else "activo: el modelo local se puede usar")
        return

    preparar()
    from openjarvis.cli import main as openjarvis_main

    sys.argv = ["jarvis", *argv]
    try:
        openjarvis_main()
    except pausa.MotorEnPausa as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(3) from None


if __name__ == "__main__":
    main()
