"""JARVIS como aplicación de escritorio: `jarvisx app`.

Abre la web de JARVIS en una ventana propia de Edge, sin pestañas ni barra de direcciones. Si el servidor no está en marcha
lo arranca, y lo para al cerrar la ventana, salvo que haga falta: porque hay recordatorios o tareas esperando su hora,
porque está programando o porque «Jarvis» está escuchando. Entonces lo para cuando ya no quede nada de eso. Si ya estaba en marcha, lo deja como estaba.

No se usa la aplicación Tauri de OpenJarvis porque arranca `jarvis serve`, que no pasa por los permisos,
la pausa ni las herramientas de JARVIS.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

URL = "http://localhost:8000"
ESPERA_S = 120.0
MUTEX_VOZ = "Local\\JARVIS-voz"  # lo tiene quien esté escuchando «Jarvis» (voz.py)
_SIN_CONSOLA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ErrorApp(RuntimeError):
    """Algo impide abrir la aplicación; el mensaje es para el usuario."""


def estado_servidor(url: str = URL) -> str:
    """"jarvis" si responde nuestro servidor, "otro" si hay otra cosa en ese puerto, "parado" si nada."""
    try:
        with urllib.request.urlopen(f"{url}/v1/jarvis/estado", timeout=5) as r:
            return "jarvis" if "pausa" in json.load(r) else "otro"
    except urllib.error.HTTPError:
        return "otro"
    except ValueError:  # contesta, pero no es nuestro JSON
        return "otro"
    except OSError:
        return "parado"


def buscar_edge() -> Path:
    for base in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        ruta = Path(os.environ.get(base, "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if ruta.is_file():
            return ruta
    raise ErrorApp("No encuentro Microsoft Edge. Abre http://localhost:8000 en tu navegador.")


def carpeta() -> Path:
    from openjarvis.core.paths import get_config_dir

    return get_config_dir()


def arrancar_servidor() -> subprocess.Popen[bytes]:
    with open(carpeta() / "servidor.log", "wb") as registro:
        return subprocess.Popen(
            [str(Path(sys.executable).with_name("python.exe")), "-m", "jarvis_ext.cli", "serve"],
            stdin=subprocess.DEVNULL, stdout=registro, stderr=subprocess.STDOUT, creationflags=_SIN_CONSOLA)


def esperar_servidor(proceso: subprocess.Popen[bytes], espera_s: float = ESPERA_S) -> None:
    limite = time.monotonic() + espera_s
    while time.monotonic() < limite:
        acabado = proceso.poll() is not None
        if estado_servidor() == "jarvis":
            return
        if acabado:
            break
        time.sleep(0.5)
    raise ErrorApp(f"El servidor de JARVIS no ha arrancado. Mira {carpeta() / 'servidor.log'}")


def parar(proceso: subprocess.Popen[bytes]) -> None:
    """Para el proceso que arrancamos y sus hijos (el python.exe del entorno lanza otro)."""
    import psutil

    try:
        padre = psutil.Process(proceso.pid)
        procesos = [*padre.children(recursive=True), padre]
    except psutil.NoSuchProcess:
        return
    for p in procesos:
        try:
            p.terminate()
        except psutil.NoSuchProcess:
            pass
    psutil.wait_procs(procesos, timeout=10)


def orden_ventana(edge: Path, perfil: Path) -> list[str]:
    # Perfil aparte: así se sabe cuándo se cierra la ventana y no se mezcla con tu navegación.
    return [str(edge), f"--app={URL}", f"--user-data-dir={perfil}", "--no-first-run",
            "--no-default-browser-check", "--disable-background-mode", "--disable-sync", "--lang=es"]


def esperar_cierre(perfil: Path, margen_s: float = 4.0) -> None:
    """Espera a que no quede ningún Edge con ese perfil.

    No basta con esperar al proceso que lanzamos: Edge a veces se relanza y el primero acaba con la ventana
    abierta. Mientras vive tiene `lockfile` en el perfil, y Windows lo borra al acabar, aunque se cuelgue.
    """
    cerrado_desde = time.monotonic()
    while time.monotonic() - cerrado_desde < margen_s:
        if (perfil / "lockfile").exists():
            cerrado_desde = time.monotonic()
        time.sleep(0.5)


def pendientes(url: str = URL, espera_s: float = 10) -> int | None:
    """Cuántos recordatorios y tareas esperan su hora, y si está programando. None si el servidor no contesta."""
    try:
        with urllib.request.urlopen(f"{url}/v1/jarvis/tareas", timeout=espera_s) as r:
            d = json.load(r)
    except (OSError, ValueError):
        return None
    return (len(d.get("recordatorios") or []) + sum(1 for t in d.get("tareas") or [] if t.get("proxima"))
            + bool(d.get("programando")))


def voz_en_marcha() -> bool:
    k = ctypes.WinDLL("kernel32")
    k.OpenMutexW.restype = ctypes.c_void_p
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.OpenMutexW(0x00100000, False, MUTEX_VOZ)  # SYNCHRONIZE
    if h:
        k.CloseHandle(h)
    return bool(h)


def cuidar(servidor: subprocess.Popen[bytes], perfil: Path, cada_s: float = 5.0) -> None:
    """Vuelve cuando ya nadie necesita el servidor."""
    from jarvis_ext import avisos

    avisado, sin_contestar = False, 0
    while servidor.poll() is None:
        esperar_cierre(perfil)
        esperan = pendientes()
        sin_contestar = sin_contestar + 1 if esperan is None else 0
        if not (esperan or voz_en_marcha() or 0 < sin_contestar < 6):
            return
        if esperan and not avisado:
            avisado = True
            que = "Me queda 1 cosa pendiente" if esperan == 1 else f"Me quedan {esperan} cosas pendientes"
            avisos.en_segundo_plano("sigo en marcha", f"{que}: avisos, tareas o algo que estoy programando. Para cerrarme del "
                                                      "todo, clic derecho en mi icono.")
        time.sleep(cada_s)


def abrir() -> None:
    from jarvis_ext import config, copias, freellmapi

    edge = buscar_edge()
    servidor = None
    estado = estado_servidor()
    if estado == "otro":
        raise ErrorApp("El puerto 8000 lo está usando otro programa. Si es un `jarvis serve`, páralo: "
                       "ese no pasa por los permisos de JARVIS.")
    cfg = config.cargar()
    freellmapi.abrir_programa(cfg.freellmapi)
    try:
        if estado == "parado":
            # Con todo cerrado, las conversaciones de la ventana se copian enteras.
            copias.si_toca(cfg.copias)
            servidor = arrancar_servidor()
            esperar_servidor(servidor)
        perfil = carpeta() / "ventana"
        subprocess.run(orden_ventana(edge, perfil), check=False)
        if servidor is not None:
            cuidar(servidor, perfil)
    finally:
        if servidor is not None:
            parar(servidor)


_ACCESO = """
$ErrorActionPreference = 'Stop'
$ruta = Join-Path ([Environment]::GetFolderPath('Desktop')) 'JARVIS.lnk'
$acceso = (New-Object -ComObject WScript.Shell).CreateShortcut($ruta)
$acceso.TargetPath = $env:JARVIS_PYTHONW
$acceso.Arguments = '-m jarvis_ext.cli bandeja'  # icono junto al reloj y Ctrl+Alt+J; abre esta ventana
$acceso.WorkingDirectory = $env:JARVIS_RAIZ
$acceso.IconLocation = $env:JARVIS_ICONO
$acceso.Description = 'JARVIS, tu asistente'
$acceso.Save()
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ruta
"""


def crear_acceso() -> str:
    """Pone «JARVIS» en el escritorio. Devuelve la ruta del acceso directo."""
    from jarvis_ext import config

    raiz = config.raiz()
    entorno = {**os.environ, "JARVIS_PYTHONW": str(Path(sys.executable).with_name("pythonw.exe")),
               "JARVIS_RAIZ": str(raiz),
               "JARVIS_ICONO": str(raiz / "OpenJarvis" / "frontend" / "public" / "favicon.ico")}
    r = subprocess.run(["powershell", "-NoProfile", "-Command", _ACCESO], env=entorno, capture_output=True,
                       encoding="utf8", errors="replace", creationflags=_SIN_CONSOLA)
    if r.returncode != 0:
        raise ErrorApp(f"No se ha podido crear el acceso directo: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def avisar(texto: str) -> None:
    """Desde el acceso directo no hay consola: el error sale en una ventana."""
    if sys.stderr is not None:
        print(texto, file=sys.stderr)
        return
    import ctypes

    ctypes.windll.user32.MessageBoxW(None, texto, "JARVIS", 0x10)


def main(argv: list[str]) -> None:
    try:
        if argv == ["--acceso-directo"]:
            print(f"creado {crear_acceso()}")
        elif argv:
            raise SystemExit("uso: jarvisx app [--acceso-directo]")
        else:
            abrir()
    except ErrorApp as exc:
        avisar(str(exc))
        raise SystemExit(1) from None
