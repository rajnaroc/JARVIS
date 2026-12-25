"""Lanzador `jarvisx`: prepara las extensiones de JARVIS y arranca la CLI de OpenJarvis.

    jarvisx instalar      copia la identidad (SOUL.md) y la config a ~/.openjarvis
    jarvisx pausa         dice si JARVIS está en pausa y por qué
    jarvisx pendientes    acciones que esperan tu sí
    jarvisx aprobar ID    aprueba una acción (solo esa vez)
    jarvisx denegar ID    la rechaza
    jarvisx auditoria [N] últimas N decisiones sobre herramientas (20)
    jarvisx voz           hablar con JARVIS por el micrófono (con `jarvisx serve` en marcha)
    jarvisx app           JARVIS en su propia ventana; arranca el servidor si hace falta
    jarvisx bandeja       icono junto al reloj y atajo Ctrl+Alt+J para abrir JARVIS (--sin-ventana: solo el icono)
                          (--acceso-directo: pone el icono en el escritorio)
    jarvisx movil         usar JARVIS desde el móvil por Tailscale (activar, vincular, revocar…)
    jarvisx nube          Gemini en el chat, opcional (clave, quitar)
    jarvisx freellmapi    modelos gratis de varias empresas, opcional (clave, quitar, desbloquear)
    jarvisx google        correo y calendario de Google, solo lectura (conectar, quitar)
    jarvisx copia         copia de seguridad ahora (listar, restaurar)
    jarvisx inicio        arrancar con Windows en segundo plano (activar, desactivar, parar)
    jarvisx <otra cosa>   igual que `jarvis <otra cosa>` (chat, ask, serve, doctor...),
                          con la pausa de FrankyCoach, las herramientas de JARVIS y sus permisos
"""

from __future__ import annotations

import functools
import logging
import shutil
import sys
from pathlib import Path

from jarvis_ext import config as jconfig
from jarvis_ext import blindaje, herramientas, honestidad, pausa, permisos, solo_local

PERSONA = Path(__file__).parent / "persona"

# Subcomandos que atienden a otros: ahí nunca se pregunta por la consola.
SERVIDORES = frozenset({"serve", "gui", "gateway", "daemon", "start", "host", "channel", "channels", "scheduler", "operators"})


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


def preparar(cfg: jconfig.JarvisConfig | None = None, *, servidor: bool = False) -> pausa.Guardia:
    """Instala la pausa, las herramientas y los permisos. Si algo falla, JARVIS no arranca."""
    cfg = cfg or jconfig.cargar()
    guardia = pausa.Guardia(cfg)
    pausa.instalar(guardia)
    pausa.Vigilante(guardia).start()

    if cfg.permisos.nube is not True:
        solo_local.instalar()
    blindaje.instalar([*cfg.permisos.rutas_lectura, *cfg.permisos.rutas_escritura],
                      solo_ollama=cfg.permisos.nube is not True)
    herramientas.registrar()
    if servidor:
        from openjarvis.core.paths import get_config_dir

        from jarvis_ext import automatizacion, avisos, copias, directo, espanol, piper, push, recordatorios, web  # aquí: FastAPI tarda y la consola no lo necesita
        from jarvis_ext.agentes import obrero
        from jarvis_ext.conexiones import servicio as conexiones

        permisos.caducar_pendientes()
        web.instalar(guardia, nube_cfg=cfg.nube, voz_cfg=cfg.voz, libre_cfg=cfg.freellmapi,
                      imagenes_cfg=cfg.imagenes, programar_cfg=cfg.programar)
        directo.instalar()
        piper.instalar()
        espanol.instalar()
        automatizacion.instalar(cfg.automatizacion, guardia,
                                automatizacion.Registro(get_config_dir() / "automatizacion.db"), oficina=obrero.abrir(cfg))
        recordar = recordatorios.Recordatorios(
            get_config_dir() / "recordatorios.db", push.y_al_movil(functools.partial(avisos.mostrar, recordatorio=True)),
            minimo_s=cfg.automatizacion.intervalo_min_s, recuperar_s=cfg.automatizacion.recuperar_h * 3600)
        recordatorios.instalar(recordar)
        recordar.empezar()
        conectado = conexiones.Conexiones(cfg)
        conexiones.instalar(conectado)
        conectado.empezar()
        copias.Vigilante(cfg.copias).start()
    # En un servidor, o sin nadie delante de la consola, se pregunta por la cola de aprobaciones.
    confirmador: permisos.Confirmador = (
        permisos.ConfirmadorCola(cfg.permisos.espera_s) if servidor or not sys.stdin.isatty()
        else permisos.ConfirmadorConsola())
    permisos.instalar(permisos.Control(permisos.Politica(cfg), confirmador, permisos.Auditoria()))
    honestidad.instalar()
    # Lo último: las herramientas solo se activan con los permisos ya puestos.
    activar_herramientas(cfg.permisos.herramientas)
    return guardia


def activar_herramientas(nombres: list[str]) -> None:
    """Activa las herramientas en la config de OpenJarvis en memoria (load_config la guarda en caché).

    No van en ~/.openjarvis/config.toml para que un `jarvis` a secas, sin permisos, no las tenga.
    """
    import openjarvis.tools  # noqa: F401 - registra las de OpenJarvis
    from openjarvis.core.config import load_config
    from openjarvis.core.registry import ToolRegistry

    desconocidas = sorted(set(nombres) - set(ToolRegistry.keys()))
    if desconocidas:
        raise SystemExit(f"jarvis.toml: herramientas desconocidas: {', '.join(desconocidas)}")
    load_config().tools.enabled = list(nombres)


def resolver_pendiente(id_accion: str, aprobar: bool) -> str:
    """Aprueba o rechaza una petición que siga pendiente."""
    from openjarvis.tools import approval_store as ap

    cola = ap.ApprovalStore()
    try:
        accion = cola.get_action(id_accion)
        if accion is None:
            return f"no existe la acción {id_accion}"
        if accion.status != ap.STATUS_PENDING:
            return f"la acción {id_accion} ya no está pendiente ({accion.status})"
        cola.update_status(id_accion, ap.STATUS_APPROVED if aprobar else ap.STATUS_DENIED)
        return f"{'aprobada' if aprobar else 'denegada'}: {accion.description}"
    finally:
        cola.close()


def listar_pendientes() -> str:
    from openjarvis.tools import approval_store as ap

    cola = ap.ApprovalStore()
    try:
        return "\n".join(f"{a.id}  {a.description}" for a in cola.list_pending()) or "nada pendiente"
    finally:
        cola.close()


def ver_auditoria(cuantas: int = 20) -> str:
    import datetime as dt

    from openjarvis.core.paths import get_config_dir
    from openjarvis.security.audit import AuditLogger

    registro = AuditLogger(get_config_dir() / "audit.db")
    eventos = registro.query(limit=10_000)
    eventos = sorted(eventos, key=lambda e: e.timestamp)[-cuantas:]
    integra, fila = registro.verify_chain()
    lineas = [f"{dt.datetime.fromtimestamp(e.timestamp):%d/%m %H:%M:%S}  {e.action_taken}  {e.content_preview[:200]}"
              for e in eventos]
    lineas.append("registro íntegro" if integra else f"REGISTRO MANIPULADO a partir de la fila {fila}")
    return "\n".join(lineas)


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

    if argv[:1] == ["pendientes"]:
        print(listar_pendientes())
        return
    if argv[:1] in (["aprobar"], ["denegar"]):
        if len(argv) != 2:
            raise SystemExit(f"uso: jarvisx {argv[0]} ID")
        print(resolver_pendiente(argv[1], argv[0] == "aprobar"))
        return
    if argv[:1] == ["auditoria"]:
        print(ver_auditoria(int(argv[1]) if len(argv) > 1 and argv[1].isdigit() else 20))
        return

    if argv[:1] == ["voz"]:
        from jarvis_ext import voz

        voz.main(jconfig.cargar().voz, argv[1:])
        return

    if argv[:1] == ["movil"]:
        from jarvis_ext import remoto

        remoto.main(argv[1:])
        return

    if argv[:1] == ["freellmapi"]:
        from jarvis_ext import freellmapi

        freellmapi.main(jconfig.cargar().freellmapi, argv[1:])
        return
    if argv[:1] == ["nube"]:
        from jarvis_ext import nube

        nube.main(jconfig.cargar().nube, argv[1:])
        return

    if argv[:1] == ["google"]:
        from jarvis_ext import google

        google.main(argv[1:])
        return

    if argv[:1] == ["copia"]:
        from jarvis_ext import copias

        copias.main(jconfig.cargar().copias, argv[1:])
        return

    if argv[:1] == ["inicio"]:
        from jarvis_ext import inicio

        inicio.main(argv[1:])
        return

    if argv[:1] == ["app"]:
        from jarvis_ext import app

        app.main(argv[1:])
        return

    if argv[:1] == ["bandeja"]:
        from jarvis_ext import bandeja

        bandeja.main(argv[1:])
        return

    preparar(servidor=any(a in SERVIDORES for a in argv))
    from openjarvis.cli import main as openjarvis_main

    sys.argv = ["jarvis", *argv]
    try:
        openjarvis_main()
    except pausa.MotorEnPausa as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(3) from None


if __name__ == "__main__":
    main()
