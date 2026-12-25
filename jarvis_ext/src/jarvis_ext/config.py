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


SECCIONES = ("pausa", "permisos", "voz", "automatizacion", "copias", "nube", "freellmapi", "bandeja",
             "imagenes", "programar", "agentes")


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
class PermisosConfig:
    """Qué puede tocar JARVIS (ver permisos.py). Sin rutas, no puede leer ni escribir nada."""

    # herramientas que tiene JARVIS al arrancar con jarvisx
    herramientas: list[str] = field(default_factory=lambda: ["calculator", "think"])
    # leer sin preguntar
    rutas_lectura: list[str] = field(default_factory=list)
    # crear y modificar, siempre con confirmación (también se pueden leer)
    rutas_escritura: list[str] = field(default_factory=list)
    # aplicaciones que se abren sin preguntar (nombre tal como sale en listar_aplicaciones)
    apps_libres: list[str] = field(default_factory=list)
    # segundos que espera el sí en la web antes de darlo por rechazado
    espera_s: float = 180.0
    # usar modelos de fuera de este ordenador: lo que escribas saldría de él
    nube: bool = False


@dataclass(slots=True)
class AutomatizacionConfig:
    """Límites de las tareas programadas y los agentes (ver automatizacion.py)."""

    # nada se repite más a menudo que esto
    intervalo_min_s: float = 300.0
    # tiempo máximo de cada ejecución (un agente puede llevar el suyo en timeout_seconds)
    max_minutos: float = 20.0
    # intentos por ejecución, y espera antes del segundo (se dobla cada vez)
    intentos: int = 3
    espera_reintento_s: float = 10.0
    # ejecuciones fallidas seguidas tras las que deja de lanzarse sola
    max_fallos: int = 3
    # si el PC estaba apagado a su hora, se hace al volver si no han pasado más horas que estas
    recuperar_h: float = 12.0
    # tareas y agentes que puede haber a la vez
    max_tareas: int = 30
    # aviso de Windows al acabar o fallar una tarea programada
    avisar: bool = True


@dataclass(slots=True)
class VozConfig:
    """Conversación por micrófono (`jarvisx voz`)."""

    # parte del nombre del dispositivo ("" = el predeterminado de Windows)
    microfono: str = ""
    altavoz: str = ""
    # tras responder, segundos en los que puedes seguir hablando sin decir «Jarvis»
    conversacion_s: float = 12.0
    # silencio que da la frase por terminada
    silencio_s: float = 0.8
    # callarlo hablando encima; con altavoces (sin cascos) se oiría a sí mismo: ponerlo a false
    interrumpir: bool = True
    interrumpir_ms: float = 400.0
    servidor: str = "http://127.0.0.1:8000"


@dataclass(slots=True)
class CopiasConfig:
    """Copias de seguridad (ver copias.py)."""

    # mejor en otro disco; "" = sin copias automáticas
    carpeta: str = ""
    cada_h: float = 24.0
    # cuántas se guardan; las más antiguas se borran
    conservar: int = 14


@dataclass(slots=True)
class NubeConfig:
    """Gemini para el chat (ver nube.py). Solo se usa si lo eliges y has guardado una clave."""

    activa: bool = False
    modelos: list[str] = field(default_factory=lambda: ["gemini-3.5-flash-lite", "gemini-4-hydrogen", "gemini-3.8-flash"])
    # peticiones al día, por si tu proyecto de Google tuviera la facturación activada
    max_dia: int = 200


@dataclass(slots=True)
class FreeLLMAPIConfig:
    """Modelos gratis de varias empresas para el chat (ver freellmapi.py). Solo si lo eliges y has guardado su clave."""

    activa: bool = False
    # las únicas empresas que pueden recibir tus mensajes, con el nombre corto que usa FreeLLMAPI; "*" son todas
    proveedores: list[str] = field(default_factory=lambda: ["google", "groq", "mistral"])
    max_dia: int = 200
    # abrir el programa al abrir la ventana de JARVIS
    abrir_con_jarvis: bool = False
    # modelos que piensan para cuando le hablas, por orden: si uno no puede, el siguiente; vacía, la voz usa el modelo
    # elegido. Solo con proveedores = ["*"], porque son modelos sueltos
    voz: list[str] = field(default_factory=list)


@dataclass(slots=True)
class BandejaConfig:
    """Icono junto al reloj y atajo de teclado para abrir JARVIS desde cualquier sitio (ver bandeja.py)."""

    # Ctrl, Alt, Mayús o Win (al menos Ctrl o Alt) + una letra, un número o F1–F12. Vacío: sin atajo
    atajo: str = "Ctrl+Alt+J"
    # abre JARVIS con el texto seleccionado en el programa que tengas delante. Ojo: Ctrl+Alt+E, 2 o 3 son €, @ y #
    atajo_texto: str = "Ctrl+Alt+K"
    # atender a «Jarvis» con la ventana cerrada nada más poner el icono. Con false se enciende a mano en su menú
    escuchar: bool = False


@dataclass(slots=True)
class ImagenesConfig:
    """Fotos y capturas que adjuntas en el chat (ver imagenes.py). Se guardan solo en este PC."""

    # Pasados estos días se borran solas. Al borrar una conversación se borran las suyas
    dias: float = 30


@dataclass(slots=True)
class ProgramarConfig:
    """Programar con modelos gratis (ver programar/). Usa FreeLLMAPI: necesita [freellmapi] activa y su clave."""

    activo: bool = False
    # donde están tus proyectos: solo se trabaja en las carpetas que hay justo dentro
    carpeta: str = ""
    # carpetas de ahí en las que no se programa. La de JARVIS nunca
    excluidos: list[str] = field(default_factory=list)
    # modelos por orden: si uno no puede o se queda sin cupo, el siguiente. «auto»: el que elija FreeLLMAPI
    modelos: list[str] = field(default_factory=lambda: ["auto"])
    # límites de cada encargo, sin contar lo que se espera a que contestes
    max_minutos: float = 30
    max_peticiones: int = 80
    # peticiones al día entre todos los encargos
    max_dia: int = 500
    # segundos que espera tu sí a una orden, y que espera a que vuelva el cupo gratis
    espera_permiso_s: float = 1800
    espera_cupo_s: float = 600


@dataclass(slots=True)
class AgentesConfig:
    """Los agentes de la página «Agentes» (ver agentes/)."""

    # cada agente guarda lo que hace en una carpeta suya de aquí dentro, sin preguntar. Tiene que estar en rutas_escritura
    carpeta: str = ""
    # modelos gratis por orden: si uno no puede o se queda sin cupo, el siguiente. Necesitan [freellmapi] activa y su clave.
    # Vacía: los agentes solo usan el modelo de este PC
    modelos: list[str] = field(default_factory=lambda: ["auto"])
    # límites cada vez que trabaja un agente, sin contar lo que se espera a que contestes o a que vuelva el cupo gratis
    max_minutos: float = 20
    max_peticiones: int = 60
    # peticiones al día entre todos
    max_dia: int = 500
    # cuántos con modelos gratis trabajan a la vez. Los del modelo de este PC, siempre de uno en uno
    a_la_vez: int = 2
    # segundos que espera tu sí, y que espera a que vuelva el cupo gratis
    espera_permiso_s: float = 1800
    espera_cupo_s: float = 1800


@dataclass(slots=True)
class JarvisConfig:
    pausa: PausaConfig = field(default_factory=PausaConfig)
    permisos: PermisosConfig = field(default_factory=PermisosConfig)
    voz: VozConfig = field(default_factory=VozConfig)
    automatizacion: AutomatizacionConfig = field(default_factory=AutomatizacionConfig)
    copias: CopiasConfig = field(default_factory=CopiasConfig)
    nube: NubeConfig = field(default_factory=NubeConfig)
    freellmapi: FreeLLMAPIConfig = field(default_factory=FreeLLMAPIConfig)
    bandeja: BandejaConfig = field(default_factory=BandejaConfig)
    imagenes: ImagenesConfig = field(default_factory=ImagenesConfig)
    programar: ProgramarConfig = field(default_factory=ProgramarConfig)
    agentes: AgentesConfig = field(default_factory=AgentesConfig)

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
    for seccion, claves in datos.items():
        destino = getattr(cfg, seccion, None) if seccion in SECCIONES else None
        if destino is None or not isinstance(claves, dict):
            raise ValueError(f"{ruta}: sección desconocida: [{seccion}]")
        for clave, valor in claves.items():
            if not hasattr(destino, clave):
                raise ValueError(f"{ruta}: clave desconocida en [{seccion}]: {clave}")
            if isinstance(getattr(destino, clave), list) and not (
                isinstance(valor, list) and all(isinstance(x, str) and x.strip() for x in valor)
            ):
                raise ValueError(f"{ruta}: [{seccion}] {clave} debe ser una lista de textos")
            setattr(destino, clave, valor)
    a = cfg.automatizacion
    if not (a.intervalo_min_s >= 60 and a.max_minutos > 0 and a.intentos >= 1 and a.max_fallos >= 1):
        raise ValueError(f"{ruta}: [automatizacion] intervalo_min_s >= 60, max_minutos > 0, intentos y max_fallos >= 1")
    if not (cfg.copias.cada_h > 0 and cfg.copias.conservar >= 1):
        raise ValueError(f"{ruta}: [copias] cada_h > 0 y conservar >= 1")
    if not cfg.imagenes.dias > 0:
        raise ValueError(f"{ruta}: [imagenes] dias > 0")
    p = cfg.programar
    if p.activo and not (p.carpeta and p.modelos and p.max_minutos > 0 and p.max_peticiones >= 1 and p.max_dia >= 1):
        raise ValueError(f"{ruta}: [programar] necesita carpeta, modelos y límites mayores que cero")
    g = cfg.agentes
    if not (g.max_minutos > 0 and g.max_peticiones >= 5 and g.max_dia >= 1 and g.a_la_vez >= 1):
        raise ValueError(f"{ruta}: [agentes] max_minutos > 0, max_peticiones >= 5, max_dia y a_la_vez >= 1")
    return cfg
