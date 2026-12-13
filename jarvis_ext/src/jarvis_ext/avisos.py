"""Avisos de Windows (los que salen abajo a la derecha)."""

from __future__ import annotations

import logging
import os
import subprocess
import threading

log = logging.getLogger("jarvis_ext.avisos")

# Los textos van por variables de entorno y se ponen como texto XML: no pueden inyectar órdenes ni etiquetas.
_ORDEN = """
$ErrorActionPreference = 'Stop'
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent('ToastText02')
$t = $xml.GetElementsByTagName('text')
[void]$t.Item(0).AppendChild($xml.CreateTextNode($env:JARVIS_TITULO))
[void]$t.Item(1).AppendChild($xml.CreateTextNode($env:JARVIS_TEXTO))
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show(
  [Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def mostrar(titulo: str, texto: str) -> bool:
    """Enseña el aviso. Devuelve False (y lo anota) si Windows no lo admite."""
    entorno = {**os.environ, "JARVIS_TITULO": f"JARVIS: {titulo}"[:100], "JARVIS_TEXTO": texto[:250]}
    try:
        p = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _ORDEN], env=entorno,
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("no se ha podido enseñar el aviso: %s", exc)
        return False
    if p.returncode:
        log.warning("no se ha podido enseñar el aviso: %s", p.stderr.decode("utf-8", "replace")[:300])
    return p.returncode == 0


def en_segundo_plano(titulo: str, texto: str) -> None:
    threading.Thread(target=mostrar, args=(titulo, texto), name="jarvis-aviso", daemon=True).start()
