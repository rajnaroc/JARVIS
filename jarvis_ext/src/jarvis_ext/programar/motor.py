"""OpenCode, encerrado: el programa que escribe el código.

Se arranca al empezar un encargo y se cierra cuando deja de hacer falta. No ve tus claves ni tu configuración:

- Entorno propio, con lo mínimo de Windows. Ni las variables de JARVIS ni las de otros programas.
- Carpetas propias en ~/.openjarvis/programar. No lee ~/.claude, ni un opencode.json que haya en el proyecto.
- Un solo proveedor de modelos, el de JARVIS (modelos.py), con una ficha que cambia en cada arranque. La clave de FreeLLMAPI no la
  conoce. No se actualiza, no comparte sesiones ni descarga nada.
- Escucha solo en este PC y con contraseña.
- Pregunta por cada lectura, escritura y orden, y contesta reglas.py.

El conector que trae OpenJarvis (agents/opencode.py) lo lanza con todos los permisos y con el entorno entero, y no sabe esperar un
permiso; de él se usa la lectura de la conversación.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import secrets
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from jarvis_ext.config import raiz
from jarvis_ext.programar.trabajo import Trabajo

VERSION = "2.6.7"
PROVEEDOR, MODELO, HERRAMIENTAS = "jarvis", "gratis", "jarvis"
# Lo que Windows necesita para que funcionen los programas. Nada más: en el resto puede haber claves.
ENTORNO = frozenset({
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATH", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA",
    "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES", "PUBLIC", "OS",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"})
# Las copias para deshacer las hace con git, que en Windows no abre rutas de más de 260 letras si no se le dice.
GIT_DE_COPIAS = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.longpaths", "GIT_CONFIG_VALUE_0": "true"}
ARRANQUE_S = 40.0


class ErrorMotor(RuntimeError):
    """OpenCode no puede trabajar; el texto es para el usuario."""


@dataclass(frozen=True, slots=True)
class Agente:
    """Uno de los dos papeles: el que planea no puede cambiar nada."""

    sistema: str
    escribe: bool
    pasos: int


def programa() -> Path:
    return raiz() / ".uv" / "opencode" / VERSION / "opencode.exe"


def terminal() -> str | None:
    """La terminal de Git, si está: los modelos la manejan mejor que PowerShell."""
    git = shutil.which("git")
    for carpeta in Path(git).parents if git else ():
        if (carpeta / "git-bash.exe").is_file() and (bash := carpeta / "bin" / "bash.exe").is_file():
            return str(bash)
    return None


def entorno_limpio() -> dict[str, str]:
    # Sin esto, lo que imprime Python con tildes le llega roto. No cambia cómo abre los archivos.
    return {k: v for k, v in os.environ.items() if k.upper() in ENTORNO} | {"PYTHONIOENCODING": "utf-8"}


def _regla(accion: str, efecto: str, que: str = "*") -> dict[str, str]:
    return {"action": accion, "resource": que, "effect": efecto}


def configurar(api: str, ficha: str, agentes: dict[str, Agente], *, contexto: int = 128_000, salida: int = 16_000) -> dict[str, Any]:
    """La configuración de OpenCode. La última regla que encaja es la que vale."""
    leer = [_regla("*", "deny"), *(_regla(x, "ask") for x in ("read", "glob", "grep")), _regla(f"{HERRAMIENTAS}_probar_web", "allow")]
    hacer = [*leer, _regla(f"{HERRAMIENTAS}_*", "allow"), *(_regla(x, "ask") for x in ("edit", "shell", "webfetch"))]
    cfg: dict[str, Any] = {
        "$schema": "https://opencode.ai/config.json",
        "update": "disable", "share": "disabled", "lsp": False, "formatter": False, "websearch": False,
        "model": f"{PROVEEDOR}/{MODELO}",
        "providers": {PROVEEDOR: {
            "name": "JARVIS", "package": "@opencode/ai/providers/openai-compatible",
            # Sin prisa: si se acaba el cupo de un modelo, la respuesta espera (modelos.py pone el tope).
            "settings": {"baseURL": f"{api}/modelo/v1", "apiKey": ficha, "timeout": False, "headerTimeout": False, "chunkTimeout": False},
            "models": {MODELO: {"name": "Modelos gratis", "limit": {"context": contexto, "output": salida}}}}},
        "policies": [_regla("provider.use", "deny"), _regla("provider.use", "allow", PROVEEDOR)],
        "mcp": {"servers": {HERRAMIENTAS: {"type": "remote", "url": f"{api}/mcp", "headers": {"Authorization": f"Bearer {ficha}"},
                                           "oauth": False, "codemode": False, "timeout": {"execution": 120_000}}}},
        "permissions": leer,
        "agents": {nombre: {"system": a.sistema, "steps": a.pasos, "permissions": hacer if a.escribe else leer}
                   for nombre, a in agentes.items()},
    }
    if bash := terminal():
        cfg["shell"] = bash
    return cfg


class Motor:
    """Un OpenCode en marcha. Las conversaciones se guardan en su carpeta, así que aguantan que se cierre."""

    def __init__(self, casa: Path, *, exe: Path | None = None) -> None:
        self.casa, self.exe = casa, exe or programa()
        self._candado = threading.RLock()
        self._trabajo: Trabajo | None = None
        self._proceso: subprocess.Popen[bytes] | None = None
        self._cliente: httpx.Client | None = None
        self._cfg: dict[str, Any] = {}

    # ── Arrancar y parar ──

    def vivo(self) -> bool:
        return self._proceso is not None and self._proceso.poll() is None

    def arrancar(self, cfg: dict[str, Any]) -> None:
        """Si ya está en marcha con esa configuración, sigue: puede tener abierto el servidor de pruebas del proyecto."""
        with self._candado:
            if self.vivo() and cfg == self._cfg:
                return
            self.parar()
            if not self.exe.is_file():
                raise ErrorMotor("Falta OpenCode, el programa que escribe el código. Ejecuta scripts\\instalar.ps1 en la carpeta de JARVIS.")
            carpeta = self.casa / "config" / "opencode"
            carpeta.mkdir(parents=True, exist_ok=True)
            (carpeta / "opencode.json").write_text(json.dumps(cfg, indent=1, ensure_ascii=False), encoding="utf-8")
            clave, registro = secrets.token_urlsafe(32), self.casa / "opencode.log"
            entorno = {
                **entorno_limpio(), **GIT_DE_COPIAS, **{f"XDG_{x}_HOME": str(self.casa / x.lower()) for x in ("CONFIG", "DATA", "CACHE", "STATE")},
                **{f"OPENCODE_DISABLE_{x}": "1" for x in ("CLAUDE_CODE", "PROJECT_CONFIG", "LSP_DOWNLOAD", "AUTOUPDATE", "MODELS_FETCH",
                                                          "FREE_MODELS")},
                "OPENCODE_PASSWORD": clave, "OPENCODE_SERVER_PASSWORD": clave}
            self._trabajo = Trabajo()
            try:
                with open(registro, "wb") as salida:
                    self._proceso = self._trabajo.lanzar([str(self.exe), "serve", "--port", "0", "--hostname", "127.0.0.1"], cwd=self.casa,
                                                         env=entorno, stdin=subprocess.DEVNULL, stdout=salida, stderr=subprocess.STDOUT)
                base = self._esperar(registro)
            except BaseException:
                self.parar()
                raise
            permiso = base64.b64encode(f"opencode:{clave}".encode()).decode()
            self._cliente = httpx.Client(base_url=base, headers={"Authorization": f"Basic {permiso}"}, timeout=60, trust_env=False)
            self._cfg = cfg

    def _esperar(self, registro: Path) -> str:
        from openjarvis.agents.opencode import _LISTENING_RE

        limite = time.monotonic() + ARRANQUE_S
        while time.monotonic() < limite:
            if m := _LISTENING_RE.search(registro.read_text("utf-8", "replace")):
                return m[1].rstrip("/")
            if not self.vivo():
                break
            time.sleep(0.05)
        raise ErrorMotor(f"OpenCode no ha arrancado. Mira {registro}")

    def parar(self) -> None:
        """Lo cierra con todo lo que haya abierto: también los servidores de prueba de los proyectos."""
        with self._candado:
            if self._cliente is not None:
                self._cliente.close()
            if self._trabajo is not None:
                self._trabajo.cerrar()
            if self._proceso is not None:
                with contextlib.suppress(subprocess.TimeoutExpired):  # Windows ya lo ha matado: solo falta que lo recoja
                    self._proceso.wait(10)
            self._cliente = self._trabajo = self._proceso = None
            self._cfg = {}

    def lanzo(self, pid: int) -> bool:
        """Si ese programa lo ha puesto en marcha él, como el servidor de pruebas de una web."""
        with self._candado:
            return self._trabajo is not None and self._proceso is not None and pid != self._proceso.pid and self._trabajo.tiene(pid)

    # ── Conversaciones ──

    def _pedir(self, metodo: str, ruta: str, **k: Any) -> Any:
        cliente = self._cliente
        if cliente is None:
            raise ErrorMotor("OpenCode está cerrado")
        try:
            r = cliente.request(metodo, ruta, **k)
        except (httpx.HTTPError, RuntimeError) as exc:  # RuntimeError: se ha cerrado a la vez
            raise ErrorMotor(f"OpenCode ha dejado de contestar ({type(exc).__name__})") from None
        if r.status_code == 404 and "SessionNotFoundError" in r.text:
            raise ErrorMotor("Ya no tengo esta conversación ni sus copias para deshacer. Encárgamelo otra vez: los archivos siguen en su carpeta.")
        if r.status_code >= 400:
            raise ErrorMotor(f"OpenCode ha dado un error {r.status_code} en {ruta.rsplit('/', 1)[-1]}")
        return r.json().get("data") if r.content else None

    def abrir(self, carpeta: Path, titulo: str, agente: str) -> str:
        sesion = self._pedir("POST", "/api/session", json={"title": titulo[:80], "agent": agente, "location": {"directory": str(carpeta)}})["id"]
        self.preparar(sesion)
        return str(sesion)

    def preparar(self, sesion: str) -> None:
        """Las órdenes de la terminal ven este entorno y no el de OpenCode, que lleva su contraseña."""
        self._pedir("PUT", f"/api/session/{sesion}/environment", json={"variables": entorno_limpio()})

    def cambiar_agente(self, sesion: str, agente: str) -> None:
        self._pedir("POST", f"/api/session/{sesion}/agent", json={"agent": agente})

    def decir(self, sesion: str, texto: str) -> str:
        """Manda un mensaje y no espera. Devuelve su número: sirve para deshacer lo que venga detrás."""
        return str(self._pedir("POST", f"/api/session/{sesion}/prompt", json={"text": texto})["id"])

    def mensajes(self, sesion: str, desde: str = "") -> list[dict[str, Any]]:
        """La conversación en orden, a partir de un mensaje. Vacía si ese mensaje aún no ha entrado en ella."""
        from openjarvis.agents.opencode import _fetch_v2_messages

        if self._cliente is None:
            raise ErrorMotor("OpenCode está cerrado")
        try:
            todos = _fetch_v2_messages(self._cliente, sesion)
        except (httpx.HTTPError, RuntimeError) as exc:
            raise ErrorMotor(f"No se puede leer lo que hace OpenCode ({type(exc).__name__})") from None
        return todos[next((i for i, m in enumerate(todos) if m.get("id") == desde), len(todos)):] if desde else todos

    def permisos(self, sesion: str) -> list[dict[str, Any]]:
        return self._pedir("GET", f"/api/session/{sesion}/permission") or []

    def peticion(self, sesion: str, permiso: dict[str, Any]) -> tuple[str, dict[str, Any], bool]:
        """Qué herramienta quiere usar, con qué argumentos (en el permiso solo va un resumen) y si hay copia para deshacerlo."""
        origen = permiso.get("source") or {}
        if origen.get("type") != "tool":
            return "", {}, False
        mensaje = self._pedir("GET", f"/api/session/{sesion}/message/{origen['messageID']}") or {}
        copia = bool((mensaje.get("snapshot") or {}).get("start"))
        for parte in mensaje.get("content") or []:
            if parte.get("type") == "tool" and parte.get("id") == origen["id"]:
                args = (parte.get("state") or {}).get("input")
                return str(parte.get("name") or ""), args if isinstance(args, dict) else {}, copia
        return "", {}, copia

    def responder(self, sesion: str, permiso: str, si: bool, motivo: str = "") -> None:
        cuerpo = {"decision": "once" if si else "reject", **({"message": motivo} if motivo else {})}
        self._pedir("POST", f"/api/session/{sesion}/permission/{permiso}/reply", json=cuerpo)

    def interrumpir(self, sesion: str) -> None:
        self._pedir("POST", f"/api/session/{sesion}/interrupt")

    def cambios(self, sesion: str, desde: str, hasta: str) -> list[dict[str, Any]]:
        """Los archivos que han cambiado entre lo que siguió a un mensaje y lo que siguió a otro."""
        return self._pedir("GET", f"/api/session/{sesion}/diff", params={"from": desde, "to": hasta}) or []

    def deshacer(self, sesion: str, mensaje: str) -> None:
        """Deja los archivos y la conversación como estaban antes de ese mensaje."""
        self._pedir("POST", f"/api/session/{sesion}/revert/stage", json={"messageID": mensaje, "files": True})
        self._pedir("POST", f"/api/session/{sesion}/revert/commit")

    def borrar(self, sesion: str) -> None:
        self._pedir("DELETE", f"/api/session/{sesion}")

    def _lanzadas(self, carpeta: Path) -> list[dict[str, Any]]:
        filas = self._pedir("GET", "/api/shell", params={"location[directory]": str(carpeta)}) or []
        return [f for f in filas if f.get("status") == "running"]

    def en_segundo_plano(self, carpeta: Path) -> list[tuple[str, str]]:
        """Órdenes que siguen en marcha, como el servidor de pruebas de una web, y dónde."""
        return [(str(f.get("command") or ""), str(f.get("cwd") or "")) for f in self._lanzadas(carpeta)]

    def cerrar_lo_lanzado(self, carpeta: Path) -> list[str]:
        """Las que ha cerrado."""
        filas = self._lanzadas(carpeta)
        for f in filas:
            self._pedir("DELETE", f"/api/shell/{f['id']}", params={"location[directory]": str(carpeta)})
        return [str(f.get("command") or "") for f in filas]
