"""Cierra caminos de OpenJarvis que no pasan por los permisos de JARVIS.

- Más archivos con aspecto de secretos: contraseñas en español, navegadores, VPN, nubes.
- Solo los agentes que usan las herramientas a través de los permisos. Otros lanzan programas o código por su cuenta.
- Solo se buscan modelos en Ollama. OpenJarvis prueba también otros puertos locales y mandaría conversaciones a
  cualquier programa que conteste en ellos, incluido otro JARVIS abierto en el 8000.
- El acceso a Google de OpenJarvis, si alguien lo usara, solo puede pedir lectura del correo y del calendario.
- Indexar documentos por la API solo alcanza las carpetas de lectura autorizadas.
"""

from __future__ import annotations

import functools
import os
import unicodedata
from fnmatch import fnmatchcase
from pathlib import PurePath, PureWindowsPath
from typing import Any

from jarvis_ext.google import PERMISOS as PERMISOS_GOOGLE

# Agentes cuyas herramientas pasan todas por ToolExecutor, y por tanto por permisos.py.
AGENTES = frozenset({
    "simple", "orchestrator", "native_react", "native_openhands", "operative", "monitor_operative", "deep_research",
    "morning_digest", "proactive",
})

# Nombres completos, en minúsculas y sin tildes.
_NOMBRES = frozenset({
    "cookies", "cookies.sqlite", "login data", "local state", "web data", "key4.db", "key3.db", "logins.json",
    "wallet.dat", "accesstokens.json", "known_hosts", "authorized_keys", "dockerconfigjson",
})
_EXTENSIONES = frozenset({".ppk", ".ovpn", ".pem", ".key", ".kdbx", ".kdb", ".pfx", ".p12", ".jks", ".keystore", ".asc",
                          ".gpg", ".rdp"})
# Nombre sin extensión. Los archivos de código (tokens.py, password.ts...) no cuentan.
_PALABRAS = (
    "secret", "secrets", "client_secret*", "client-secret*", "token", "tokens", "*_token", "*-token", "*_tokens",
    "contrasena", "contrasenas", "*contrasenas*", "clave", "claves", "claves_*", "claves-*", "claves *", "password",
    "passwords", "passwd", "pass", "*passwords*", "api_key*", "api-key*", "apikey*", "service-account*",
    "service_account*", "recovery-codes*", "recovery_codes*", "codigos de recuperacion*", "codigos-recuperacion*",
    "codigos_recuperacion*", "frase semilla*", "seed phrase*", "credenciales*", "credentials*",
)
_CODIGO = frozenset({".py", ".pyi", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".rs", ".go", ".java", ".kt", ".cs", ".cpp", ".c",
                     ".h", ".rb", ".php", ".css", ".scss", ".html", ".vue", ".svelte", ".sql", ".swift"})
_CARPETAS = frozenset({".aws", ".azure", ".gnupg", ".ssh", ".kube", ".docker", ".openjarvis"})


def parece_secreto(ruta: Any) -> bool:
    """¿El nombre sugiere contraseñas o claves? Es por el nombre: no sustituye a guardarlas en un gestor."""
    p = PureWindowsPath(str(ruta)) if not isinstance(ruta, PurePath) else ruta
    partes = [_llano(x) for x in p.parts]
    if not partes:
        return False
    nombre = partes[-1]
    raiz, punto, ext = nombre.rpartition(".")
    tallo, extension = (raiz, punto + ext) if raiz else (nombre, "")
    if nombre in _NOMBRES or extension in _EXTENSIONES or _CARPETAS & set(partes):
        return True
    if ".git" in partes and nombre in ("config", "credentials"):
        return True
    return extension not in _CODIGO and any(fnmatchcase(tallo, patron) for patron in _PALABRAS)


def _llano(texto: str) -> str:
    """Minúsculas y sin tildes. Windows ignora los puntos y espacios del final, así que aquí también."""
    descompuesto = unicodedata.normalize("NFKD", texto.casefold().rstrip(". "))
    return "".join(c for c in descompuesto if not unicodedata.combining(c))


class AgenteNoPermitido(KeyError):
    """Ese tipo de agente actuaría sin pasar por los permisos."""

    def __str__(self) -> str:
        return str(self.args[0])


def instalar(lectura: list[str], *, solo_ollama: bool = True) -> None:
    """Idempotente. Se llama antes de crear el servidor o el agente."""
    from openjarvis.core.registry import AgentRegistry, EngineRegistry
    from openjarvis.security import file_policy

    original = getattr(file_policy.is_sensitive_file, "_jarvis_original", file_policy.is_sensitive_file)

    @functools.wraps(original)
    def is_sensitive_file(path: Any) -> bool:
        return original(path) or parece_secreto(path)

    is_sensitive_file._jarvis_original = original  # type: ignore[attr-defined]
    file_policy.is_sensitive_file = is_sensitive_file  # type: ignore[assignment]

    base = super(AgentRegistry, AgentRegistry)

    def get(cls: Any, key: str) -> Any:
        if key not in AGENTES:
            raise AgenteNoPermitido(f"El agente «{key}» no está permitido en JARVIS: no pasaría por sus permisos")
        return base.get(key)

    AgentRegistry.get = classmethod(get)  # type: ignore[method-assign]
    AgentRegistry.contains = classmethod(lambda cls, key: key in AGENTES and base.contains(key))  # type: ignore[method-assign]
    AgentRegistry.keys = classmethod(lambda cls: tuple(k for k in base.keys() if k in AGENTES))  # type: ignore[method-assign]

    # OpenJarvis pide permiso para modificar el correo y el calendario. La lista es la misma en todos sus conectores.
    from openjarvis.connectors import oauth

    oauth.GOOGLE_ALL_SCOPES[:] = PERMISOS_GOOGLE

    if solo_ollama:
        # Solo se filtra la lista, que es lo que recorre la búsqueda: pedir otro motor por su nombre sigue valiendo.
        todos = super(EngineRegistry, EngineRegistry)
        EngineRegistry.keys = classmethod(lambda cls: tuple(k for k in todos.keys() if k == "ollama"))  # type: ignore[method-assign]

    # La usa /v1/memory/index: sin ella indexaría cualquier archivo del ordenador.
    os.environ["OPENJARVIS_WORKSPACE"] = os.pathsep.join(lectura)


def desinstalar() -> None:
    """Deja OpenJarvis como estaba (para los tests)."""
    from openjarvis.core.registry import AgentRegistry, EngineRegistry
    from openjarvis.security import file_policy

    if "keys" in vars(EngineRegistry):
        del EngineRegistry.keys
    file_policy.is_sensitive_file = getattr(file_policy.is_sensitive_file, "_jarvis_original",
                                            file_policy.is_sensitive_file)
    for nombre in ("get", "contains", "keys"):
        if nombre in vars(AgentRegistry):
            delattr(AgentRegistry, nombre)
    os.environ.pop("OPENJARVIS_WORKSPACE", None)
