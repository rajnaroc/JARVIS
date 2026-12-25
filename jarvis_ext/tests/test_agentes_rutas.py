"""Rutas de la página «Agentes», con el gestor, el planificador y el historial de verdad. El trabajo lo hace una oficina de mentira."""

from __future__ import annotations

import datetime as dt
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, FastAPI, Request
from fastapi.testclient import TestClient
from test_automatizacion import entorno, esperar, resultado  # noqa: F401 - entorno es una fixture

from jarvis_ext import automatizacion as au
from jarvis_ext import ejecuciones
from jarvis_ext.agentes import rutas, vigias
from jarvis_ext.config import AgentesConfig, AutomatizacionConfig, JarvisConfig, PermisosConfig

NUEVO = {"nombre": "Botas", "encargo": "Busca botas baratas", "usa": ["web"]}


@pytest.fixture
def m(entorno, tmp_path, monkeypatch):  # noqa: F811
    docs, bajadas, fuera = tmp_path / "Documentos", tmp_path / "Bajadas", tmp_path / "Fuera"
    for c in (docs, docs / "Facturas", docs / ".oculta", bajadas, fuera):
        c.mkdir()
    cfg = JarvisConfig(permisos=PermisosConfig(rutas_lectura=[str(bajadas), str(docs)], rutas_escritura=[str(docs)]),
                       agentes=AgentesConfig(carpeta=str(docs / "JARVIS")), automatizacion=AutomatizacionConfig(max_tareas=4))
    e = entorno
    e.cfg.max_tareas, e.oficina.cfg, e.docs, e.bajadas, e.fuera, e.movil, e.abierto = 4, cfg, docs, bajadas, fuera, False, []
    e.oficina.reparto = SimpleNamespace(problema=lambda: None, contador=SimpleNamespace(hoy=lambda: 7))
    monkeypatch.setattr(au.Planificador, "vigias", vigias.Vigias(cfg, e.registro, lambda url: None, lambda *a: None))
    monkeypatch.setattr(au, "planificador", lambda: e.plan)
    monkeypatch.setattr(rutas.os, "startfile", lambda f: e.abierto.append(Path(f)), raising=False)
    app = FastAPI()

    @app.middleware("http")
    async def quien(request: Request, sigue):
        request.state.dispositivo = "movil" if e.movil else None
        return await sigue(request)

    router = APIRouter()
    rutas.anadir_rutas(router)
    app.include_router(router)
    c = TestClient(app)
    e.get = lambda r="", **k: c.get(f"/agentes{r}", **k)
    e.post = lambda r="", d=None: c.post(f"/agentes{r}", json=d if d is not None else {})
    e.put = lambda r, d: c.put(f"/agentes{r}", json=d)
    e.borrar = lambda r: c.delete(f"/agentes{r}")
    e.nuevo = lambda **k: e.post("", {**NUEVO, **k}).json()
    return e


def test_crear_y_ver(m):
    a = m.nuevo(carpetas=[str(m.docs / "Facturas")])
    assert (a["nombre"], a["encargo"], a["cerebro"], a["usa"], a["estado"], a["veces"], a["archivos"]) == ("Botas", "Busca botas baratas", "internet", ["web"], "nuevo", [], [])
    assert a["carpetas"] == [str(m.docs / "Facturas")] and a["propia"] == str(m.docs / "JARVIS" / "Botas") and not Path(a["propia"]).exists()
    d = m.get().json()
    assert [x["nombre"] for x in d["agentes"]] == ["Botas"] and d["problema"] is None and d["pausa"] is None and (d["hoy"], d["max_dia"], d["en_el_pc"]) == (7, 500, True)
    assert m.gestor.get_agent(a["id"])["config"]["schedule_type"] == "manual"


def test_dos_con_el_mismo_nombre_no_comparten_carpeta(m):
    (m.docs / "JARVIS" / "Recetas").mkdir(parents=True)  # ya era tuya
    assert [Path(m.nuevo(nombre=n)["propia"]).name for n in ("Botas", "botas", "Recetas", "a/b: c?")] == ["Botas", "botas (2)", "Recetas (2)", "a b c"]
    assert m.post("", NUEVO).status_code == 409  # máximo cuatro


@pytest.mark.parametrize(("nombre", "encargo", "queda"), [
    ("", "Dime qué tiempo hace", "Dime qué tiempo hace"), ("", "Busca cada día las mejores ofertas de portátiles con buena batería", "Busca cada día las mejores ofertas de"),
    ("  Mi   agente ", "x", "Mi agente")])
def test_el_nombre(m, nombre, encargo, queda):
    assert m.nuevo(nombre=nombre, encargo=encargo)["nombre"] == queda


@pytest.mark.parametrize(("cambio", "dice"), [
    ({"encargo": "  "}, "Escribe qué"), ({"usa": ["correo"]}, "correo ni tu calendario"), ({"cerebro": "pc", "usa": ["equipo"]}, "de uno en uno"),
    ({"carpetas": [r"C:\Windows"]}, "rutas_lectura"), ({"cuando": {"tipo": "interval", "valor": "60"}}, "El intervalo mínimo son 5 minutos."),
    ({"cuando": {"tipo": "cron", "valor": "xx"}}, "No entiendo el horario"), ({"cuando": {"tipo": "una_vez", "valor": "2020-01-01T10:00"}}, "Esa hora ya ha pasado."),
    ({"cuando": {"tipo": "web", "valor": "tienda"}}, "https://"), ({"cuando": {"tipo": "carpeta", "valor": r"C:\Windows"}}, "no puede leerla")])
def test_lo_que_no_vale_se_explica(m, cambio, dice):
    r = m.post("", {**NUEVO, **cambio})
    assert r.status_code == 422 and dice in r.json()["detail"] and m.gestor.list_agents() == []


def test_valores_que_no_existen(m):
    for mal in ({"cerebro": "otro"}, {"usa": ["todo"]}, {"cuando": {"tipo": "nunca"}}, {"cuando": {"tipo": "web", "valor": "https://a.es", "cada_s": 5}}):
        assert m.post("", {**NUEVO, **mal}).status_code == 422


def test_cambiarlo(m):
    a = m.nuevo()
    m.gestor.update_agent(a["id"], status="needs_attention")
    assert m.get(f"/{a['id']}").json()["estado"] == "parado"
    b = m.put(f"/{a['id']}", {**NUEVO, "nombre": "Zapatos", "cuando": {"tipo": "cron", "valor": "0 8 * * *"}}).json()
    assert b["nombre"] == "Zapatos" and b["propia"] == a["propia"] and b["estado"] == "nuevo" and b["cuando"]["valor"] == "0 8 * * *"
    assert dt.datetime.fromtimestamp(b["proxima"]).hour == 8


def test_uno_de_los_de_antes(m):
    id_ = m.gestor.create_agent("Viejo", "deep_research", {"instruction": "Investiga", "tools": ["file_read"], "model": "otro", "system_prompt": "s"})["id"]
    a = m.get(f"/{id_}").json()
    assert a["cerebro"] is None and a["encargo"] == "Investiga" and a["propia"] == "" and a["archivos"] == []
    assert m.get(f"/{id_}/archivo", params={"nombre": "a.md"}).status_code == 404
    b = m.put(f"/{id_}", {**NUEVO, "nombre": "Viejo"}).json()
    config = m.gestor.get_agent(id_)
    assert b["cerebro"] == "internet" and "tools" not in config["config"] and "model" not in config["config"] and config["agent_type"] == "orchestrator"


def test_lanzarlo_y_ver_lo_que_ha_hecho(m):
    a = m.nuevo()
    m.oficina.hacer = lambda t: resultado("A 40 €" + "x" * 3000)
    d = m.post(f"/{a['id']}/lanzar").json()
    assert d["estado"] == "bien" and d["veces"][0]["detalle"].startswith("A 40 €") and len(d["veces"][0]["detalle"]) > 3000 and not d["veces"][0]["programada"]
    assert d["veces"][0]["pasos"][0]["texto"] == "Busca «botas»" and len(d["detalle"]) == 400
    assert m.get().json()["agentes"][0]["estado"] == "bien"


def test_mientras_trabaja(m, monkeypatch):
    monkeypatch.setattr(au.Planificador, "_aparte", lambda self, hacer: threading.Thread(target=hacer, daemon=True).start())
    a, sigue = m.nuevo(), threading.Event()

    def hacer(t):
        t.pedido = "¿Y en azul?"
        with t.paso("", "Abre https://a.es"):
            while not sigue.is_set():
                t.dormir(0.05)
        return resultado("ya")

    m.oficina.hacer = hacer
    m.post(f"/{a['id']}/lanzar", {"texto": "¿Y en azul?"})
    esperar(lambda: m.get(f"/{a['id']}").json()["actividad"] == "Abre https://a.es")
    d = m.get(f"/{a['id']}").json()
    assert d["estado"] == "trabajando" and d["veces"][0]["estado"] == "en marcha" and d["veces"][0]["pedido"] == "¿Y en azul?" and d["veces"][0]["pasos"][-1]["bien"] is None
    assert m.post(f"/{a['id']}/lanzar").status_code == 409 and m.post(f"/{a['id']}/pausa", {"si": True}).status_code == 409
    ejecuciones.de_agente(a["id"]).actividad = "Espero tu permiso"
    assert m.get(f"/{a['id']}").json()["estado"] == "permiso"
    assert m.post(f"/{a['id']}/parar").status_code == 200
    esperar(lambda: m.get(f"/{a['id']}").json()["estado"] == "cancelada")
    assert m.post(f"/{a['id']}/parar").status_code == 409


def test_uno_que_espera_mucho_no_se_lanza_dos_veces(m, monkeypatch):
    monkeypatch.setattr(au.Planificador, "_aparte", lambda self, hacer: threading.Thread(target=hacer, daemon=True).start())
    a = m.nuevo()
    m.oficina.hacer = lambda t: [t.dormir(0.05) for _ in range(1000)]
    m.post(f"/{a['id']}/lanzar")
    esperar(lambda: ejecuciones.de_agente(a["id"]))
    m.gestor.update_agent(a["id"], status="idle")  # como cuando OpenJarvis lo da por muerto
    with pytest.raises(ValueError):
        m.plan.lanzar(a["id"])
    m.ejecutor.execute_tick(a["id"])
    assert len(m.oficina.vistos) <= 1 and m.post(f"/{a['id']}/lanzar").status_code == 409


def test_cuando_no_se_puede_lanzar(m):
    a, b = m.nuevo(), m.nuevo(cerebro="pc", usa=["correo"])
    m.oficina.reparto.problema = lambda: "FreeLLMAPI no está abierto"
    m.guardia.pausada = True
    assert m.get().json()["pausa"] == "Franky"
    ra, rb = m.post(f"/{a['id']}/lanzar", {"texto": "x"}), m.post(f"/{b['id']}/lanzar")
    assert ra.status_code == rb.status_code == 409 and "no está abierto" in ra.json()["detail"] and "en pausa: Franky" in rb.json()["detail"]
    assert m.gestor.get_pending_messages(a["id"]) == []


def test_un_mensaje(m):
    a = m.nuevo()
    m.oficina.hacer = lambda t: resultado("vale")
    d = m.post(f"/{a['id']}/lanzar", {"texto": " ¿Y en azul? "}).json()
    assert m.gestor.list_messages(a["id"])[-1]["content"] == "¿Y en azul?" and d["pendiente"] == "¿Y en azul?"  # la oficina de mentira no lo recoge


def test_dejar_de_trabajar_solo(m):
    a = m.nuevo(cuando={"tipo": "interval", "valor": "3600"})
    assert a["proxima"]
    d = m.post(f"/{a['id']}/pausa", {"si": True}).json()
    assert d["pausado"] and d["proxima"] is None
    assert not m.post(f"/{a['id']}/pausa", {"si": False}).json()["pausado"]


def test_borrarlo_deja_lo_que_guardo(m):
    a = m.nuevo()
    m.post(f"/{a['id']}/lanzar")
    Path(a["propia"]).mkdir(parents=True)
    (Path(a["propia"]) / "informe.md").write_text("x")
    assert m.borrar(f"/{a['id']}").json() == {"borrado": a["id"]}
    assert m.get(f"/{a['id']}").status_code == 404 and m.registro.ultimas() == [] and (Path(a["propia"]) / "informe.md").exists()
    assert Path(m.nuevo()["propia"]).name == "Botas (2)"


def test_borrarlo_mientras_trabaja(m, monkeypatch):
    monkeypatch.setattr(au.Planificador, "_aparte", lambda self, hacer: threading.Thread(target=hacer, daemon=True).start())
    a = m.nuevo()
    m.oficina.hacer = lambda t: [t.dormir(0.05) for _ in range(1000)]
    m.post(f"/{a['id']}/lanzar")
    esperar(lambda: m.oficina.vistos)
    m.borrar(f"/{a['id']}")
    esperar(lambda: ejecuciones.de_agente(a["id"]) is None)
    time.sleep(0.1)
    assert m.registro.ultimas() == [] and m.registro._c.execute("SELECT COUNT(*) FROM detalles").fetchone()[0] == 0


# ── Archivos ──


@pytest.fixture
def con_archivos(m):
    a = m.nuevo()
    p = Path(a["propia"])
    (p / "Viejos").mkdir(parents=True)
    (p / "informe.docx").write_bytes(b"docx")
    (p / "Viejos" / "a.html").write_text("<script>1</script>")
    (p / "programa.exe").write_bytes(b"MZ")
    (m.docs / "secreto.txt").write_text("x")
    return m, a


def test_lo_que_ha_guardado(con_archivos):
    m, a = con_archivos
    d = {x["nombre"]: x["se_abre"] for x in m.get(f"/{a['id']}").json()["archivos"]}
    assert d == {"informe.docx": True, "Viejos/a.html": True, "programa.exe": False}


def test_descargar_solo_lo_suyo(con_archivos):
    m, a = con_archivos
    r = m.get(f"/{a['id']}/archivo", params={"nombre": "Viejos/a.html"})
    assert r.content == b"<script>1</script>" and r.headers["content-disposition"].startswith("attachment") and r.headers["x-content-type-options"] == "nosniff"
    for n in ("../secreto.txt", "../../secreto.txt", str(m.docs / "secreto.txt"), "no.txt", "", "Viejos", "\\\\servidor\\x", "informe.docx:x"):
        assert m.get(f"/{a['id']}/archivo", params={"nombre": n}).status_code == 404


def test_abrir_en_este_pc(con_archivos):
    m, a = con_archivos
    p = Path(a["propia"])
    assert m.post(f"/{a['id']}/abrir", {"archivo": "informe.docx"}).status_code == 200 and m.post(f"/{a['id']}/abrir").status_code == 200
    assert m.abierto == [p / "informe.docx", p]
    assert m.post(f"/{a['id']}/abrir", {"archivo": "programa.exe"}).status_code == 409 and m.post(f"/{a['id']}/abrir", {"archivo": "../../secreto.txt"}).status_code == 404
    m.movil = True
    assert m.post(f"/{a['id']}/abrir").status_code == 403 and len(m.abierto) == 2 and not m.get().json()["en_el_pc"]


def test_abrir_antes_de_guardar_nada(m):
    assert m.post(f"/{m.nuevo()['id']}/abrir").status_code == 409


def test_elegir_carpetas(m):
    d = m.get("/carpetas").json()
    assert [(c["nombre"], c["escribe"]) for c in d["carpetas"]] == [("Bajadas", False), ("Documentos", True)]
    d = m.get("/carpetas", params={"dentro_de": str(m.docs)}).json()
    assert [c["nombre"] for c in d["carpetas"]] == ["Facturas"] and d["arriba"] == ""
    assert m.get("/carpetas", params={"dentro_de": str(m.docs / "Facturas")}).json()["arriba"] == str(m.docs)
    for c in (str(m.fuera), str(m.docs / "no"), "..", r"C:\Windows"):
        assert m.get("/carpetas", params={"dentro_de": c}).status_code == 404


def test_vigilar(m):
    a = m.nuevo(cuando={"tipo": "carpeta", "valor": str(m.bajadas)})
    assert a["cuando"] == {"tipo": "carpeta", "valor": str(m.bajadas), "cada_s": 3600}
    b = m.nuevo(cuando={"tipo": "web", "valor": "https://a.example/", "cada_s": 7200})
    assert b["cuando"]["cada_s"] == 7200
    (m.docs / "JARVIS" / "Botas").mkdir(parents=True)
    r = m.put(f"/{a['id']}", {**NUEVO, "cuando": {"tipo": "carpeta", "valor": a["propia"]}})
    assert r.status_code == 422 and "sí mismo" in r.json()["detail"]
