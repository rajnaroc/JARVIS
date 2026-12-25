"""La música y el volumen de Windows, sin instalar nada.

La música va por los controles multimedia de Windows (los del aviso que sale al cambiar el volumen): valen para Spotify, para
una pestaña del navegador y para casi cualquier reproductor, y dicen si de verdad se ha hecho. El volumen, por Core Audio.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from typing import Any

ACCIONES = {"ver": "", "pausar": "TryPauseAsync", "seguir": "TryPlayAsync", "siguiente": "TrySkipNextAsync",
            "anterior": "TrySkipPreviousAsync"}


class ErrorMultimedia(Exception):
    """Fallo esperable: su texto se le enseña al usuario."""


# ---------------------------------------------------------------------------
# Música
# ---------------------------------------------------------------------------

# La acción va por una variable de entorno y sale de ACCIONES: no se puede inyectar nada. Los títulos vuelven como JSON.
_ORDEN = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and
  $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Esperar($op, $tipo) {
  $t = $asTask.MakeGenericMethod($tipo).Invoke($null, @($op))
  if (-not $t.Wait(4000)) { throw 'el reproductor no contesta' }
  $t.Result
}
$G = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
$P = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType = WindowsRuntime]
function Titulo($s) { try { (Esperar ($s.TryGetMediaPropertiesAsync()) $P) } catch { $null } }
$m = Esperar ($G::RequestAsync()) $G
$suenan = @($m.GetSessions() | Where-Object { "$($_.GetPlaybackInfo().PlaybackStatus)" -eq 'Playing' })
$s = if ($suenan.Count) { $suenan[0] } else { $m.GetCurrentSession() }
if ($null -eq $s) { '{"hay": false}'; exit }
$accion, $hecho = $env:JARVIS_ACCION, $true
$antes = Titulo $s
if ($accion -eq 'TryPauseAsync') {
  foreach ($x in $suenan) { $hecho = (Esperar ($x.TryPauseAsync()) ([bool])) -and $hecho }
} elseif ($accion) { $hecho = Esperar ($s.$accion()) ([bool]) }
$t = $antes
if ($accion -like 'TrySkip*' -and $hecho) {
  for ($i = 0; $i -lt 10 -and "$($t.Title)" -eq "$($antes.Title)"; $i++) { Start-Sleep -Milliseconds 200; $t = Titulo $s }
}
@{ hay = $true; sonaba = $suenan.Count -gt 0; hecho = $hecho; titulo = "$($t.Title)"; artista = "$($t.Artist)"
   app = "$($s.SourceAppUserModelId)" } | ConvertTo-Json -Compress
"""


def reproductor(accion: str) -> dict[str, Any]:
    """Hace la acción en lo que esté sonando y cuenta qué hay. {"hay": False} si no hay ningún reproductor abierto."""
    try:
        p = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _ORDEN], capture_output=True,
                           env={**os.environ, "JARVIS_ACCION": ACCIONES[accion]}, stdin=subprocess.DEVNULL, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return json.loads(p.stdout.decode("utf-8", "replace"))
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        raise ErrorMultimedia("Windows no me deja manejar la música ahora mismo.") from exc


def _que(r: dict[str, Any]) -> str:
    app = str(r.get("app") or "").rpartition("!")[2].removesuffix(".exe")
    titulo = " ".join(str(r.get("titulo") or "").split())[:120]
    artista = " ".join(str(r.get("artista") or "").split())[:80]
    return (f"«{titulo}»" + (f", de {artista}" if artista else "") if titulo else "lo que sonaba") + (f" ({app})" if app else "")


def musica(accion: str) -> str:
    if accion not in ACCIONES:
        raise ErrorMultimedia(f"No sé hacer «{accion}». Puedo: {', '.join(ACCIONES)}.")
    r = reproductor(accion)
    if not r.get("hay"):
        raise ErrorMultimedia("No hay ningún reproductor abierto.")
    if accion == "ver":
        return f"Suena {_que(r)}." if r.get("sonaba") else f"No suena nada. En pausa: {_que(r)}."
    if accion == "pausar" and not r.get("sonaba"):
        raise ErrorMultimedia("Ya no sonaba nada.")
    if not r.get("hecho"):
        raise ErrorMultimedia(f"El reproductor no me ha dejado: sigue como estaba. Hay {_que(r)}.")
    return {"pausar": "En pausa: ", "seguir": "Suena otra vez: "}.get(accion, "Ahora suena: ") + f"{_que(r)}."


# ---------------------------------------------------------------------------
# Volumen
# ---------------------------------------------------------------------------

class _Guid(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]


@contextlib.contextmanager
def altavoz() -> Iterator[Callable[..., None]]:
    """El volumen del altavoz de Windows: `llamar(número, (tipos,), valores…)` sobre IAudioEndpointVolume."""
    if sys.platform != "win32":
        raise ErrorMultimedia("Solo sé manejar el volumen de Windows.")
    ole = ctypes.OleDLL("ole32")

    def guid(texto: str) -> Any:
        g = _Guid()
        ole.CLSIDFromString(ctypes.c_wchar_p(texto), ctypes.byref(g))
        return ctypes.byref(g)

    def metodo(objeto: ctypes.c_void_p, numero: int, tipos: tuple[Any, ...], *valores: Any) -> None:
        tabla = ctypes.cast(objeto, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *tipos)(tabla[numero])(objeto, *valores)

    with contextlib.suppress(OSError):  # el hilo ya usaba COM de otra manera: vale igual
        ole.CoInitializeEx(None, 0)
    p, objetos = ctypes.c_void_p, []
    try:
        lista, aparato, volumen_ = p(), p(), p()
        ole.CoCreateInstance(guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), None, 23,
                             guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}"), ctypes.byref(lista))
        objetos.append(lista)
        metodo(lista, 4, (ctypes.c_int, ctypes.c_int, p), 0, 1, ctypes.byref(aparato))  # GetDefaultAudioEndpoint
        objetos.append(aparato)
        metodo(aparato, 3, (p, ctypes.c_uint32, p, p), guid("{5CDF2C82-841E-4546-9722-0CF74078229A}"), 23, None,
               ctypes.byref(volumen_))  # Activate
        objetos.append(volumen_)
        yield lambda numero, tipos, *valores: metodo(volumen_, numero, tipos, *valores)
    except OSError as exc:
        raise ErrorMultimedia("No encuentro ningún altavoz.") from exc
    finally:
        for objeto in reversed(objetos):
            tabla = ctypes.cast(objeto, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            ctypes.WINFUNCTYPE(ctypes.c_ulong, p)(tabla[2])(objeto)  # Release


def leer_volumen(llamar: Callable[..., None]) -> tuple[int, bool]:
    nivel, mudo = ctypes.c_float(), ctypes.c_int()
    llamar(9, (ctypes.c_void_p,), ctypes.byref(nivel))
    llamar(15, (ctypes.c_void_p,), ctypes.byref(mudo))
    return round(nivel.value * 100), bool(mudo.value)


def volumen(accion: str, nivel: int | None = None) -> str:
    """«ver», «poner» (nivel de 0 a 100), «subir» o «bajar» (nivel: cuánto, 10 si no se dice), «silenciar» y «sonar»."""
    if accion not in ("ver", "poner", "subir", "bajar", "silenciar", "sonar"):
        raise ErrorMultimedia(f"No sé hacer «{accion}» con el volumen.")
    if accion == "poner" and nivel is None:
        raise ErrorMultimedia("Falta a qué nivel, de 0 a 100.")
    with altavoz() as llamar:
        ahora, _ = leer_volumen(llamar)
        if accion in ("silenciar", "sonar"):
            llamar(14, (ctypes.c_int, ctypes.c_void_p), int(accion == "silenciar"), None)
        elif accion != "ver":
            cambio = 10 if nivel is None else abs(nivel)
            quiere = nivel if accion == "poner" else ahora + (cambio if accion == "subir" else -cambio)
            llamar(7, (ctypes.c_float, ctypes.c_void_p), max(0, min(100, quiere or 0)) / 100, None)
            if accion != "bajar":
                llamar(14, (ctypes.c_int, ctypes.c_void_p), 0, None)  # si estaba en silencio, no se oiría
        queda, mudo = leer_volumen(llamar)  # lo que hay de verdad, no lo que se ha pedido
    return f"Volumen al {queda} %" + (", en silencio." if mudo else ".")
