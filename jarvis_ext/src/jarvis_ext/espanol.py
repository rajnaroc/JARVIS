"""Textos del servidor en español: plantillas de agentes y herramientas que enseña la web.

Solo cambia lo que se ve. Al modelo le llegan las descripciones originales de las herramientas:
con ellas se midió que las usa bien (docs/fase4-herramientas.md, §5).
"""

from __future__ import annotations

import dataclasses
import functools
from typing import Any

REGLA = "\n\nResponde siempre en español, también en los informes y en lo que guardes en memoria."

PLANTILLAS = {
    "code_reviewer": ("Revisor de código", "Vigila los cambios de un repositorio, revisa la calidad y busca fallos."),
    "inbox_triager": ("Bandeja de entrada", "Mira correo y mensajería, los ordena por prioridad y los resume."),
    "personal_deep_research": ("Investigar en mis datos", "Busca en tus datos y hace informes citando de dónde sale todo."),
    "research_monitor": ("Novedades de un tema", "Busca artículos, noticias y blogs sobre tu tema y guarda lo que encuentra."),
}

HERRAMIENTAS = {
    "calculator": "Hace cálculos.",
    "think": "Borrador para razonar paso a paso.",
    "retrieval": "Busca información en los documentos indexados, con su origen.",
    "llm": "Hace una consulta aparte a un modelo de lenguaje.",
    "file_read": "Lee un archivo.",
    "file_write": "Crea o modifica un archivo.",
    "apply_patch": "Aplica un parche a un archivo.",
    "pdf_extract": "Saca el texto de un PDF.",
    "web_search": "Busca en Internet.",
    "http_request": "Descarga una dirección web o llama a una API.",
    "get_weather": "Dice el tiempo que hace y la previsión.",
    "fx_macro_data": "Datos oficiales de bancos centrales y oficinas de estadística.",
    "code_interpreter": "Ejecuta código Python y devuelve lo que imprime.",
    "code_interpreter_docker": "Ejecuta código Python aislado en Docker.",
    "repl": "Ejecuta Python conservando las variables entre llamadas.",
    "shell_exec": "Ejecuta una orden en la consola.",
    "docker_shell_exec": "Ejecuta una orden dentro de un contenedor de Docker.",
    "memory_store": "Guarda un texto para consultarlo después.",
    "memory_retrieve": "Recupera textos guardados.",
    "memory_search": "Busca en los textos guardados.",
    "memory_index": "Indexa un archivo o una carpeta.",
    "memory_manage": "Consulta o cambia la memoria permanente del agente.",
    "user_profile_manage": "Consulta o cambia tu perfil.",
    "skill_manage": "Crea, carga o borra habilidades del agente.",
    "channel_send": "Envía un mensaje por un servicio de mensajería.",
    "channel_list": "Lista los servicios de mensajería disponibles.",
    "channel_status": "Comprueba la conexión con la mensajería.",
    "git_status": "Muestra el estado de un repositorio git.",
    "git_diff": "Muestra los cambios de un repositorio git.",
    "git_log": "Muestra los últimos commits.",
    "git_commit": "Hace un commit.",
    "db_query": "Consulta una base de datos SQLite o PostgreSQL.",
    "image_generate": "Genera una imagen a partir de un texto.",
    "audio_transcribe": "Pasa un audio a texto.",
    "text_to_speech": "Convierte un texto en audio.",
    "kg_add_entity": "Añade un elemento al grafo de conocimiento.",
    "kg_add_relation": "Relaciona dos elementos del grafo de conocimiento.",
    "kg_query": "Consulta el grafo de conocimiento.",
    "kg_neighbors": "Busca elementos relacionados con otro en el grafo.",
    "digest_collect": "Reúne lo reciente de las fuentes conectadas (correo, calendario…).",
    "scan_chunks": "Busca por significado en los documentos, leyendo el texto.",
    "knowledge_sql": "Consulta con SQL, solo lectura, los documentos indexados.",
    "knowledge_search": "Busca en tus correos, mensajes y documentos indexados.",
    "calendar_upcoming": "Próximos eventos del Calendario de Apple (solo en Mac).",
    "calendar_search": "Busca eventos en el Calendario de Apple (solo en Mac).",
    "check_permission": "Mira si ya habías respondido a una petición parecida.",
    "queue_action": "Propone una acción y espera tu aprobación.",
    "get_pending_actions": "Lista las acciones que esperan tu aprobación.",
    "record_decision": "Anota tu respuesta a una petición.",
    "execute_pending_actions": "Ejecuta las acciones aprobadas.",
    "browser": "Maneja un navegador web: abrir páginas, pulsar, escribir y capturar.",
}

FUENTES = {
    "weather": "El tiempo",
    "news_rss": "Noticias (RSS)",
    "github_notifications": "Avisos de GitHub",
}

PISTAS_OAUTH = {
    "google": "Crea un OAuth 2.0 Client ID de tipo «Desktop app».",
    "strava": "Crea una aplicación de API con «localhost» como dominio de «callback».",
    "spotify": "Crea una aplicación y añade esta «redirect URI»: http://127.0.0.1:8888/callback",
}

_CANAL = " messaging channel"


def traducir_herramienta(h: dict[str, Any]) -> dict[str, Any]:
    texto = HERRAMIENTAS.get(h["name"])
    if texto is None and h["description"].endswith(_CANAL):
        texto = f"Mensajería por {h['description'].removesuffix(_CANAL)}."
    return {**h, "description": texto} if texto else h


def traducir_plantilla(t: dict[str, Any]) -> dict[str, Any]:
    """Nombre y descripción en español, y la orden de contestar en español. Las del usuario no se tocan."""
    if t.get("source") != "built-in" or t.get("id") not in PLANTILLAS:
        return t
    nombre, descripcion = PLANTILLAS[t["id"]]
    nueva = {**t, "name": nombre, "description": descripcion}
    for clave in ("system_prompt", "system_prompt_template"):
        if nueva.get(clave):
            nueva[clave] += REGLA
    return nueva


def _traducir_fuentes() -> None:
    from openjarvis.connectors import oauth
    from openjarvis.core.registry import ConnectorRegistry

    for clave, nombre in FUENTES.items():
        if ConnectorRegistry.contains(clave):
            ConnectorRegistry.get(clave).display_name = nombre
    for clave, pista in PISTAS_OAUTH.items():
        if clave in oauth.OAUTH_PROVIDERS:
            oauth.OAUTH_PROVIDERS[clave] = dataclasses.replace(oauth.OAUTH_PROVIDERS[clave], setup_hint=pista)


def instalar() -> None:
    import openjarvis.connectors  # noqa: F401  (registra las fuentes)
    from openjarvis.agents.manager import AgentManager
    from openjarvis.server import agent_manager_routes as rutas

    if getattr(rutas.build_tools_list, "_jarvis", False):
        return
    _traducir_fuentes()
    herramientas, plantillas = rutas.build_tools_list, AgentManager.list_templates

    @functools.wraps(herramientas)
    def build_tools_list() -> list[dict[str, Any]]:
        return [traducir_herramienta(h) for h in herramientas()]

    @functools.wraps(plantillas)
    def list_templates() -> list[dict[str, Any]]:
        return [traducir_plantilla(t) for t in plantillas()]

    build_tools_list._jarvis = True  # type: ignore[attr-defined]
    rutas.build_tools_list = build_tools_list
    AgentManager.list_templates = staticmethod(list_templates)
