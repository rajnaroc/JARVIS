"""Qué puede hacer un agente que programa, mirando siempre el archivo de verdad.

OpenCode tiene sus propias reglas, pero comparan nombres escritos y en Windows un archivo tiene muchos: `GIT~1` es `.git`,
`.env::$DATA` es `.env`, y un enlace dentro del proyecto puede llevar a cualquier sitio. Por eso OpenCode pregunta por cada
operación y contesta este módulo: lo que está dentro de la carpeta se hace, las órdenes te las pregunta y lo demás no.
"""

from __future__ import annotations

import re
from pathlib import Path, PureWindowsPath
from typing import Any

from jarvis_ext.permisos import AUTOEJECUTABLES, Decision, Politica, RutaNoValida, Veredicto, dentro, resolver

# Escribir aquí equivale a ejecutar más tarde sin preguntar.
EJECUTAN = AUTOEJECUTABLES | {".opencode", ".idea", ".cursor"}
# Plantillas sin claves: son parte normal de un proyecto.
MUESTRAS = frozenset({".env.example", ".env.sample", ".env.template"})
LEER = frozenset({"read", "glob", "grep"})
ESCRIBIR = frozenset({"write", "edit"})

_ORDENES = tuple((re.compile(p, re.IGNORECASE | re.MULTILINE), motivo) for p, motivo in (
    (r"\bgit\b[^;|&\n]*\s(push|send-pack)\b|\b(npm|pnpm|yarn|bun)\s+publish\b|\bgh\s+\w|\bdocker\s+push\b|\btwine\s+upload\b"
     r"|(^|[;&|]\s*|\bnpx\s+(-y\s+|--yes\s+)?)(vercel|surge)\b|\b(vercel|netlify|wrangler|firebase|flyctl?)\s+(deploy|publish|login)\b",
     "publica en Internet: eso lo haces tú cuando quieras"),
    (r"\bgit\b[^;|&\n]*\s(reset\s+[^;|&\n]*--hard|clean\s+-|config\s+[^;|&\n]*--(global|system))",
     "borra cambios sin vuelta atrás o cambia tu configuración de git"),
    # La terminal es la de Git: ahí C:\ es /c
    (r"\brm\b[^;|&\n]*\s[\"']?/([a-z]/?)?\*?[\"']?(\s|$|[;|&])", "borra la raíz de un disco"),
    (r"\brm\b[^;|&\n]*\s[\"']?/[a-z]/(windows|users|program files)(\s\(x86\)|/[^/\s\"']+)?/?\*?[\"']?(\s|$|[;|&])",
     "borra carpetas del sistema"),
    (r"\b(rm|rmdir|mv|del|remove-item)\b[^;|&\n]*[\s\"'=/\\]\.\.([\\/\s\"']|$)", "borra o mueve cosas de fuera del proyecto"),
    (r"\b(ssh|scp|sftp|nc|ncat|telnet)(\.exe)?\s", "se conecta a otro equipo"),
    # Nadie sabe qué programa es «/PID 24672», y «/IM node.exe» cierra también los tuyos
    (r"\b(taskkill|tskill|pkill|killall|stop-process|spps|kill-port)\b|\bwmic\b[^;|&\n]*\b(delete|terminate)\b"
     r"|(^|[;&|(])\s*(xargs\b[^;|&\n]*\s)?kill\b[^;|&\n]*(\s\d{2,}|\s-W\b|\s--winpid\b)|(?<!\|)\|\s*(xargs\b[^;|&\n]*\s)?kill\b",
     "cierra programas, y podría cerrar uno del usuario. Lo que has lanzado tú se cierra con jarvis_cerrar_servidor"),
))


def _si(motivo: str = "") -> Decision:
    return Decision(Veredicto.PERMITIR, motivo)


def _no(motivo: str) -> Decision:
    return Decision(Veredicto.DENEGAR, motivo)


def ruta_real(proyecto: Path, ruta: Any) -> Path:
    """El archivo al que se llega de verdad. RutaNoValida si está fuera del proyecto o no se puede saber."""
    if not isinstance(ruta, str) or not ruta.strip():
        raise RutaNoValida("falta la ruta")
    escrita = PureWindowsPath(ruta)
    for parte in escrita.parts[1 if escrita.anchor else 0:]:
        # Windows quita los puntos y espacios del final, y «nul» o «con» no son archivos.
        if parte not in (".", "..") and (parte != parte.rstrip(" .") or PureWindowsPath(parte).is_reserved()):
            raise RutaNoValida("ese nombre no vale en Windows")
    if escrita.anchor and not escrita.is_absolute():
        raise RutaNoValida("usa una ruta dentro de la carpeta del proyecto")  # «\\x» o «C:x»
    real = resolver(str(Path(ruta) if escrita.is_absolute() else proyecto / ruta))
    if not dentro(real, [proyecto]):
        raise RutaNoValida("está fuera de la carpeta del proyecto")
    return real


def subcarpeta(proyecto: Path, donde: Any) -> str:
    """Dónde se ejecuta una orden, dicho desde la carpeta del proyecto. «» si es ella misma."""
    relativa = ruta_real(proyecto, donde).relative_to(resolver(str(proyecto))) if donde else Path()
    return "" if relativa == Path() else relativa.as_posix()


def es_secreto(ruta: Path) -> bool:
    from openjarvis.security import file_policy  # blindaje.py cambia la función: hay que pedírsela al módulo cada vez

    return ruta.name.casefold() not in MUESTRAS and file_policy.is_sensitive_file(ruta)


def _orden(proyecto: Path, args: dict[str, Any]) -> Decision:
    orden = str(args.get("command") or "")
    if args.get("workdir"):
        ruta_real(proyecto, args["workdir"])
    d = Politica._terminal(orden)  # noqa: SLF001 - las mismas órdenes prohibidas que para el resto de JARVIS
    if d.veredicto is Veredicto.DENEGAR:
        return d
    for patron, motivo in _ORDENES:
        if patron.search(orden):
            return _no(f"la orden {motivo}")
    return Decision(Veredicto.CONFIRMAR, "ejecuta una orden en tu ordenador")


def decidir(proyecto: Path, herramienta: str, args: dict[str, Any]) -> Decision:
    """`proyecto` tiene que ser ya la ruta real de la carpeta."""
    try:
        if herramienta in LEER:
            real = ruta_real(proyecto, args.get("path") or ".")
            return _no("ese archivo puede tener contraseñas") if es_secreto(real) else _si()
        if herramienta in ESCRIBIR:
            real = ruta_real(proyecto, args.get("path"))
            if EJECUTAN & {p.casefold() for p in real.relative_to(proyecto).parts}:
                return _no("lo que se escribe ahí se ejecuta solo más tarde")
            if es_secreto(real):
                return _no("ahí van contraseñas: las escribe el usuario")
            return _si()
        if herramienta == "shell":
            return _orden(proyecto, args)
    except RutaNoValida as exc:
        return _no(str(exc))
    if herramienta == "webfetch":
        if not re.match(r"https?://[^/\s]+", str(args.get("url") or "")):
            return _no("esa dirección no es una página web")
        return Decision(Veredicto.CONFIRMAR, "abre una página de Internet")
    return _no("esa herramienta no se usa al programar")
