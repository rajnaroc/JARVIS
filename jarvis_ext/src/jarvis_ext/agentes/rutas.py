"""Rutas de «Agentes», bajo /v1/jarvis/agentes. El trabajo lo hace obrero.py y lo lanza automatizacion.py.

    GET    /agentes                 todos, con lo que hacen ahora
    POST   /agentes                 crea uno
    GET    /agentes/carpetas        las que se le pueden marcar, de una en una hacia dentro
    GET    /agentes/{id}            uno, con las últimas veces que ha trabajado y lo que ha guardado
    PUT    /agentes/{id}            lo cambia. Uno de los de antes pasa a ser de los nuevos
    DELETE /agentes/{id}            lo borra; lo que haya guardado se queda en su carpeta
    POST   /agentes/{id}/lanzar     a trabajar ahora, con un mensaje si quieres
    POST   /agentes/{id}/parar
    POST   /agentes/{id}/pausa      deja de trabajar solo, o vuelve
    GET    /agentes/{id}/archivo    descarga uno de los que ha guardado
    POST   /agentes/{id}/abrir      un archivo o su carpeta, en este PC
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any, Literal

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from jarvis_ext import automatizacion as au
from jarvis_ext import ejecuciones
from jarvis_ext.agentes import perfil, vigias
from jarvis_ext.agentes.documentos import FORMATOS
from jarvis_ext.permisos import RutaNoValida, dentro, resolver

SE_ABREN = frozenset({*FORMATOS, ".png", ".jpg", ".jpeg", ".webp", ".gif"})  # nunca un programa que haya acabado ahí
MAX_ARCHIVOS, VECES = 200, 20


class Cuando(BaseModel):
    tipo: Literal["manual", "cron", "interval", "una_vez", "carpeta", "web"] = "manual"
    valor: str = Field(default="", max_length=2000)
    cada_s: float = Field(default=vigias.CADA_WEB_S, ge=vigias.MIN_WEB_S, le=30 * 86_400)  # solo para las webs


class Datos(BaseModel):
    nombre: str = Field(default="", max_length=60)
    encargo: str = Field(max_length=8000)
    cerebro: Literal["internet", "pc"] = "internet"
    usa: list[Literal["web", "equipo", "mover", "ordenes", "correo"]] = []
    carpetas: list[str] = Field(default=[], max_length=20)
    cuando: Cuando = Cuando()


class Mensaje(BaseModel):
    texto: str = Field(default="", max_length=8000)


class Pausa(BaseModel):
    si: bool


class Abrir(BaseModel):
    archivo: str = Field(default="", max_length=500)  # vacío: la carpeta


def anadir_rutas(router: Any) -> None:
    def del_pc(request: Request) -> bool:
        return getattr(request.state, "dispositivo", None) is None

    def plan() -> au.Planificador:
        p = au.planificador()
        if p is None or p.oficina is None:
            raise HTTPException(503, "Los agentes todavía se están preparando")
        return p

    def buscar(id_: str) -> tuple[au.Planificador, dict[str, Any]]:
        p = plan()
        a = p._manager.get_agent(id_)  # noqa: SLF001
        if a is None or a["status"] == "archived":
            raise HTTPException(404, "Ese agente ya no existe")
        return p, a

    @router.get("/agentes")
    def ver_todos(request: Request) -> dict[str, Any]:
        p = plan()
        pausa = p.guardia.ultimo()
        lista = [resumen(p, a) for a in p._manager.list_agents()]  # noqa: SLF001
        return {"agentes": sorted(lista, key=lambda a: -(a["momento"] or a["creado"])), "problema": p.oficina.problema(),
                "pausa": pausa.motivo if pausa.pausada else None, "hoy": p.oficina.reparto.contador.hoy(), "max_dia": p.oficina.cfg.agentes.max_dia,
                "en_el_pc": del_pc(request)}

    @router.post("/agentes")
    def crear(d: Datos) -> dict[str, Any]:
        p = plan()
        return entero(p, dar_de_alta(p, d))

    @router.get("/agentes/carpetas")
    def carpetas(dentro_de: str = "") -> dict[str, Any]:
        return _carpetas(plan(), dentro_de)

    @router.get("/agentes/{id_}")
    def ver(id_: str) -> dict[str, Any]:
        return entero(*buscar(id_))

    @router.put("/agentes/{id_}")
    def cambiar(id_: str, d: Datos) -> dict[str, Any]:
        p, a = buscar(id_)
        nombre = _nombre(d)
        propia = (a["config"] or {}).get("propia") if perfil.es_nuevo(a) else None  # al cambiarle el nombre sigue con su carpeta
        config = preparar(p, d, propia or _carpeta_libre(p, nombre))
        parado = {} if a["status"] in ("running", "paused") else {"status": "idle"}  # si se había parado por fallar, vuelve a intentarlo
        a = p._manager.update_agent(id_, name=nombre, agent_type="orchestrator", config=config, **parado)  # noqa: SLF001
        p.repasar()
        return entero(p, a)

    @router.delete("/agentes/{id_}")
    def borrar(id_: str) -> dict[str, Any]:
        p, _ = buscar(id_)
        p.borrar(id_)
        return {"borrado": id_}

    @router.post("/agentes/{id_}/lanzar")
    def lanzar(id_: str, m: Mensaje) -> dict[str, Any]:
        p, a = buscar(id_)
        if a["status"] == "running" or ejecuciones.de_agente(id_):
            raise HTTPException(409, "Está trabajando. Espera a que acabe o páralo.")
        de_internet = perfil.sin_grafica(a)
        if perfil.es_nuevo(a) and (problema := p.oficina.problema(de_internet)):
            raise HTTPException(409, problema)
        if not de_internet and (pausa := p.guardia.ultimo()).pausada:
            raise HTTPException(409, f"Piensa con el modelo de tu PC, que está en pausa: {pausa.motivo}. Prueba cuando acabe.")
        if m.texto.strip():
            p._manager.send_message(id_, m.texto.strip())  # noqa: SLF001
        try:
            p.lanzar(id_)
        except ValueError:
            raise HTTPException(409, "Está trabajando. Espera a que acabe o páralo.") from None
        return entero(*buscar(id_))

    @router.post("/agentes/{id_}/parar")
    def parar(id_: str) -> dict[str, Any]:
        p, a = buscar(id_)
        if not ejecuciones.cancelar(id_):
            raise HTTPException(409, "No está trabajando")
        return entero(p, a)

    @router.post("/agentes/{id_}/pausa")
    def pausar(id_: str, d: Pausa) -> dict[str, Any]:
        p, a = buscar(id_)
        if a["status"] == "running":
            raise HTTPException(409, "Está trabajando. Espera a que acabe o páralo.")
        (p._manager.pause_agent if d.si else p._manager.resume_agent)(id_)  # noqa: SLF001
        return entero(*buscar(id_))

    @router.get("/agentes/{id_}/archivo", response_class=FileResponse)
    def descargar(id_: str, nombre: str) -> FileResponse:
        archivo = _suyo(*buscar(id_), nombre)
        # Siempre como descarga: una web guardada no se abre con los permisos de la de JARVIS.
        return FileResponse(archivo, filename=archivo.name, headers={"X-Content-Type-Options": "nosniff"})

    @router.post("/agentes/{id_}/abrir")
    def abrir(id_: str, d: Abrir, request: Request) -> dict[str, bool]:
        if not del_pc(request):
            raise HTTPException(403, "Solo se puede abrir en el PC. Desde aquí, descárgalo.")
        p, a = buscar(id_)
        if d.archivo:
            archivo = _suyo(p, a, d.archivo)
            if archivo.suffix.casefold() not in SE_ABREN:
                raise HTTPException(409, "Ese archivo no es un documento: ábrelo tú desde la carpeta.")
            os.startfile(archivo)
        else:
            carpeta = perfil.leer(a, p.oficina.cfg).propia
            if not carpeta.is_dir():
                raise HTTPException(409, "Todavía no ha guardado nada.")
            os.startfile(carpeta)
        return {"abierto": True}


# ── Lo que se enseña ──


def resumen(p: au.Planificador, a: dict[str, Any]) -> dict[str, Any]:
    c, testigo = a["config"] or {}, ejecuciones.de_agente(a["id"])
    ultima = next(iter(p.registro.ultimas(1, a["id"])), None)
    nuevo = perfil.es_nuevo(a)
    estado = _estado(a, testigo, ultima)
    return {
        "id": a["id"], "nombre": a["name"], "encargo": str(c.get("instruction") or c.get("system_prompt") or ""), "cerebro": c.get("cerebro") if nuevo else None,
        "usa": [u for u in c.get("usa") or [] if u in perfil.USOS] if nuevo else [], "carpetas": list(c.get("carpetas") or []) if nuevo else [],
        "cuando": {"tipo": str(c.get("schedule_type") or "manual"), "valor": str(c.get("schedule_value") or ""), "cada_s": float(c.get("cada_s") or vigias.CADA_WEB_S)},
        "proxima": p.siguiente(a["id"]) if a["status"] != "paused" else None, "pausado": a["status"] == "paused", "creado": a.get("created_at") or 0,
        "estado": estado, "actividad": _actividad(testigo), "momento": (ultima["fin"] or ultima["inicio"]) if ultima else None,
        # Uno que se ha parado solo tras varios fallos lo cuenta en su memoria.
        "detalle": str(a.get("summary_memory") or "").removeprefix("ERROR: ")[:400] if estado == "parado" else ultima["detalle"][:400] if ultima else "",
    }


def _estado(a: dict[str, Any], testigo: ejecuciones.Testigo | None, ultima: dict[str, Any] | None) -> str:
    if testigo is not None:
        return "permiso" if testigo.actividad == "Espero tu permiso" else "cola" if testigo.queda() == float("inf") else "trabajando"
    if a["status"] == "needs_attention":
        return "parado"
    return ultima["estado"] if ultima else "nuevo"


def _actividad(testigo: ejecuciones.Testigo | None) -> str:
    if testigo is None:
        return ""
    haciendo = next((x["texto"] for x in reversed(testigo.pasos) if x["bien"] is None), "")
    return testigo.actividad or haciendo or ("Pensando" if testigo.queda() != float("inf") else "Espera a que acabe otro")


def entero(p: au.Planificador, a: dict[str, Any]) -> dict[str, Any]:
    testigo = ejecuciones.de_agente(a["id"])
    veces = p.registro.con_detalle(a["id"], VECES)
    if testigo is not None and veces and veces[0]["id"] == testigo.id:
        veces[0] |= testigo.detalle()
    pendientes = p._manager.get_pending_messages(a["id"]) if testigo is None or not testigo.pedido else []  # noqa: SLF001
    propia = perfil.leer(a, p.oficina.cfg).propia if perfil.es_nuevo(a) else None
    return {**resumen(p, a), "veces": veces, "pendiente": "\n\n".join(m["content"] for m in pendientes), "propia": str(propia) if propia else "",
            "archivos": _archivos(propia) if propia else []}


def _archivos(carpeta: Path) -> list[dict[str, Any]]:
    salida = []
    for raiz, carpetas, nombres in os.walk(carpeta):
        carpetas[:] = [c for c in carpetas if not c.startswith(".")][:50]
        for n in nombres:
            f = Path(raiz) / n
            try:
                s = f.stat()
            except OSError:
                continue
            salida.append({"nombre": f.relative_to(carpeta).as_posix(), "peso": s.st_size, "momento": s.st_mtime, "se_abre": f.suffix.casefold() in SE_ABREN})
        if len(salida) > 2000:
            break
    return sorted(salida, key=lambda x: -x["momento"])[:MAX_ARCHIVOS]


def _suyo(p: au.Planificador, a: dict[str, Any], nombre: str) -> Path:
    if not perfil.es_nuevo(a):
        raise HTTPException(404, "Ese archivo ya no está")
    propia = perfil.leer(a, p.oficina.cfg).propia
    try:
        archivo = resolver(str(propia / nombre))
    except RutaNoValida:
        raise HTTPException(404, "Ese archivo ya no está") from None
    if not dentro(archivo, [propia.resolve()]) or not archivo.is_file():
        raise HTTPException(404, "Ese archivo ya no está")
    return archivo


# ── Lo que se guarda ──


def dar_de_alta(p: au.Planificador, d: Datos) -> dict[str, Any]:
    """Crea el agente. También lo usa el chat (herramientas/tareas.py)."""
    if len(p._manager.list_agents()) >= p.cfg.max_tareas:  # noqa: SLF001
        raise HTTPException(409, f"Ya hay {p.cfg.max_tareas} agentes, que es el máximo. Borra alguno.")
    nombre = _nombre(d)
    config = preparar(p, d, _carpeta_libre(p, nombre))
    a = p._manager.create_agent(nombre, "orchestrator", config)  # noqa: SLF001
    p.repasar()
    return a


def legibles(p: au.Planificador) -> list[str]:
    """Todas las que JARVIS puede leer."""
    return [str(c) for c in perfil.validas(p.oficina.cfg.permisos.rutas_lectura, p.oficina.cfg)]


def preparar(p: au.Planificador, d: Datos, propia: str) -> dict[str, Any]:
    """La configuración, comprobada. Lo que no vale se dice con sus palabras."""
    cfg = p.oficina.cfg
    if not cfg.agentes.carpeta:
        raise HTTPException(409, p.oficina.problema())
    if not d.encargo.strip():
        raise HTTPException(422, "Escribe qué tiene que hacer.")
    if malas := [u for u in d.usa if d.cerebro not in perfil.USOS[u]]:
        raise HTTPException(422, {"correo": "Con los modelos de Internet no puede leer tu correo ni tu calendario: elige el modelo de tu PC.",
                                  "equipo": "El modelo de tu PC piensa de uno en uno: el equipo es solo para los modelos de Internet."}[malas[0]])
    carpetas = []
    for c in d.carpetas:
        buena = perfil.validas([c], cfg)
        if not buena:
            raise HTTPException(422, f"JARVIS no puede leer {c}: no existe o no está en rutas_lectura de jarvis.toml.")
        carpetas.append(str(buena[0]))
    c, valor = d.cuando, d.cuando.valor.strip()
    try:
        if c.tipo in (vigias.CARPETA, vigias.WEB):
            valor = p.vigias.comprobar(c.tipo, valor, propia)
        else:
            au.validar(c.tipo, valor, p.cfg.intervalo_min_s)
            if c.tipo == au.UNA_VEZ and au.dt.datetime.fromisoformat(valor).timestamp() <= time.time():
                raise au.HorarioNoValido("esa hora ya ha pasado")
    except (au.HorarioNoValido, vigias.NoVale) as exc:
        texto = str(exc)
        raise HTTPException(422, texto[:1].upper() + texto[1:].rstrip(".") + ".") from None
    return {"cerebro": d.cerebro, "instruction": d.encargo.strip(), "usa": sorted(set(d.usa)), "carpetas": list(dict.fromkeys(carpetas)), "propia": propia,
            "schedule_type": c.tipo, "schedule_value": "" if c.tipo == "manual" else valor, **({"cada_s": c.cada_s} if c.tipo == vigias.WEB else {})}


def _nombre(d: Datos) -> str:
    nombre = " ".join(d.nombre.split())
    if nombre:
        return nombre
    palabras = " ".join(d.encargo.split())
    corto = palabras if len(palabras) <= 40 else palabras[:40].rsplit(" ", 1)[0]
    return corto.rstrip(" ,.;:") or "Agente"


def _carpeta_libre(p: au.Planificador, nombre: str) -> str:
    """Un nombre de carpeta que no use otro agente, aunque aún no haya guardado nada."""
    base = re.sub(r"\s+", " ", re.sub(r'[\x00-\x1f<>:"/\\|?*]', " ", nombre)).strip(" .")[:60].rstrip(" .") or "Agente"
    if re.fullmatch(r"(?i)con|prn|aux|nul|(?:com|lpt)\d", base):
        base = f"Agente {base}"
    usadas = {str((a["config"] or {}).get("propia") or "").casefold() for a in p._manager.list_agents(include_archived=True)}  # noqa: SLF001
    for n in range(1, 1000):
        libre = base if n == 1 else f"{base} ({n})"
        if libre.casefold() not in usadas and not perfil.propia(libre, p.oficina.cfg).exists():
            return libre
    raise HTTPException(409, "Ponle otro nombre.")


def _carpetas(p: au.Planificador, dentro_de: str) -> dict[str, Any]:
    cfg = p.oficina.cfg
    escribe = [Path(r).expanduser().resolve() for r in cfg.permisos.rutas_escritura]
    raices = [Path(r).expanduser().resolve() for r in dict.fromkeys([*cfg.permisos.rutas_lectura, *cfg.permisos.rutas_escritura])]
    raices = [r for r in dict.fromkeys(raices) if r.is_dir() and not any(r != o and r.is_relative_to(o) for o in raices)]

    def una(c: Path) -> dict[str, Any]:
        return {"ruta": str(c), "nombre": c.name or str(c), "escribe": dentro(c, escribe)}

    if not dentro_de:
        return {"ruta": "", "arriba": None, "carpetas": [una(r) for r in raices]}
    aqui = perfil.validas([dentro_de], cfg)
    if not aqui:
        raise HTTPException(404, "Esa carpeta no existe o JARVIS no puede leerla.")
    hijas = []
    with os.scandir(aqui[0]) as entradas:
        for e in entradas:
            if e.is_dir(follow_symlinks=False) and not e.is_junction() and not e.name.startswith((".", "$")):
                hijas.append(una(Path(e.path)))
    return {**una(aqui[0]), "arriba": "" if aqui[0] in raices else str(aqui[0].parent), "carpetas": sorted(hijas, key=lambda x: x["nombre"].casefold())[:500]}
