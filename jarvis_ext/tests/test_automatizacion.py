"""Tareas programadas: con el gestor, el planificador y el ejecutor reales de OpenJarvis y sin modelo."""

from __future__ import annotations

import datetime as dt
import http.server
import threading
import time
from types import SimpleNamespace

import httpx
import pytest

from jarvis_ext import automatizacion as au
from jarvis_ext import ejecuciones, pausa, permisos
from jarvis_ext.config import AgentesConfig, AutomatizacionConfig, JarvisConfig, PermisosConfig
from jarvis_ext.herramientas import tareas
from jarvis_ext.herramientas._base import ErrorHerramienta

AHORA = dt.datetime(2026, 12, 14, 10, 0)  # lunes


class GuardiaFalsa:
    pausada = False

    def ultimo(self):
        return pausa.EstadoPausa(self.pausada, "Franky")

    def comprobar(self) -> None:
        if self.pausada:
            raise pausa.MotorEnPausa("JARVIS está en pausa: Franky")


class Oficina:
    """Los agentes nuevos (agentes/obrero.py) sin modelo ni navegador."""

    def __init__(self) -> None:
        self.cfg = JarvisConfig(agentes=AgentesConfig(max_minutos=5))
        self.turno, self.hacer, self.vistos = threading.BoundedSemaphore(2), lambda t: resultado("hecho por el nuevo"), []
        self.avisos, self.novedad, self.dado_por_visto = [], None, []

    def vigias(self, registro):
        return SimpleNamespace(mirar=lambda *a: self.novedad, visto=lambda *a: self.dado_por_visto.append(a))

    def avisar(self, *a):
        self.avisos.append(a)

    def problema(self, de_internet=True):
        return self.reparto.problema() if de_internet else None

    def trabajar(self, ejecutor, agente, testigo):
        self.vistos.append((agente["name"], testigo.causa, testigo.leyo_privado, testigo.queda() > 61))
        with testigo.paso("", "Busca «botas»") as p:
            p["bien"] = True
        testigo.archivos.append("a.md")
        testigo.contar("kilo")
        return self.hacer(testigo)


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    import openjarvis.agents.scheduler as modulo
    from openjarvis.agents.executor import AgentExecutor
    from openjarvis.agents.manager import AgentManager
    from openjarvis.core.events import EventBus

    monkeypatch.setattr(modulo, "AgentScheduler", modulo.AgentScheduler)
    monkeypatch.setattr(au.Planificador, "_aparte", lambda self, hacer: hacer())  # cada una acaba antes de seguir con el test
    for n in ("execute_tick", "_run_with_retries", "_finalize_tick", "_set_activity", "_invoke_agent"):
        monkeypatch.setattr(AgentExecutor, n, getattr(AgentExecutor, n))
    cfg = AutomatizacionConfig(espera_reintento_s=0.01, max_minutos=1)
    guardia, registro, avisos = GuardiaFalsa(), au.Registro(tmp_path / "a.db"), []
    oficina = Oficina()
    au.instalar(cfg, guardia, registro, avisar=lambda *a: avisos.append(a), oficina=oficina)
    gestor, bus = AgentManager(tmp_path / "agentes.db"), EventBus()
    ejecutor = AgentExecutor(gestor, bus)
    e = SimpleNamespace(cfg=cfg, guardia=guardia, registro=registro, avisos=avisos, gestor=gestor, ejecutor=ejecutor, oficina=oficina,
                        plan=modulo.AgentScheduler(gestor, ejecutor, event_bus=bus), llamadas=0)
    e.plan.cada_s = 0.0

    def poner(hacer):
        def invocar(self, agente):
            e.llamadas += 1
            return hacer(agente)

        monkeypatch.setattr(AgentExecutor, "_invoke_agent", invocar)

    e.poner = poner
    e.crear = lambda tipo="interval", valor=600, **k: gestor.create_agent(
        "tarea", "orchestrator", {"schedule_type": tipo, "schedule_value": valor, **k})["id"]
    poner(lambda _: resultado("hecho"))
    yield e
    ejecuciones.cancelar_todas("fin del test")
    e.plan.stop(timeout=5)
    registro.cerrar()
    gestor.close()


def resultado(texto: str):
    from openjarvis.agents._stubs import AgentResult

    return AgentResult(content=texto, turns=1)


def vencer(e, id_: str) -> None:
    """Hace que le toque ya."""
    e.plan.repasar()
    e.plan._agents[id_]["next_fire"] = 0
    e.plan._check_due_agents()


def estados(e) -> list[str]:
    return [x["estado"] for x in e.registro.ultimas()]


def esperar(condicion, segundos: float = 5.0) -> None:
    limite = time.monotonic() + segundos
    while not condicion():
        assert time.monotonic() < limite, "no ha ocurrido a tiempo"
        time.sleep(0.01)


# --- horarios ---------------------------------------------------------------

@pytest.mark.parametrize(("tipo", "valor"), [
    ("interval", 299), ("interval", 0), ("interval", -5), ("interval", "nan"), ("interval", None),
    ("cron", "* * * * *"), ("cron", "*/4 * * * *"), ("cron", "0,1 8 * * *"), ("cron", "no es cron"), ("una_vez", "ayer")])
def test_horarios_que_no_valen(tipo, valor) -> None:
    with pytest.raises(au.HorarioNoValido):
        au.validar(tipo, valor, 300)


@pytest.mark.parametrize(("tipo", "valor"), [("interval", 300), ("cron", "0 8 * * *"), ("cron", "*/5 * * * *"),
                                             ("una_vez", "2026-12-24T18:00"), ("manual", "")])
def test_horarios_que_valen(tipo, valor) -> None:
    au.validar(tipo, valor, 300)


def test_recupera_lo_perdido_una_vez_y_solo_si_es_reciente() -> None:
    ahora = AHORA.timestamp()
    ayer = ahora - 86400
    assert au.proxima("cron", "0 8 * * *", ayer, ahora, 12 * 3600) == ahora + au.GRACIA_S  # a las 8 estaba apagado
    manana = dt.datetime(2026, 12, 15, 8).timestamp()
    assert au.proxima("cron", "0 8 * * *", ahora - 3600, ahora, 12 * 3600) == manana  # ya se hizo
    assert au.proxima("cron", "0 8 * * *", ayer, ahora, 3600) == manana  # demasiado tarde
    assert au.proxima("interval", 600, ayer, ahora, 3600) == ahora + au.GRACIA_S
    assert au.proxima("interval", 600, ahora - 60, ahora, 3600) == ahora + 540


# --- planificador -----------------------------------------------------------

def test_se_lanza_y_queda_anotada(entorno) -> None:
    id_ = entorno.crear()
    vencer(entorno, id_)
    assert estados(entorno) == ["bien"]
    assert entorno.avisos == [("tarea", "hecho")]
    assert 590 < entorno.plan.siguiente(id_) - time.time() <= 600


def test_un_horario_malo_no_tira_los_demas(entorno) -> None:
    mala, buena = entorno.crear("cron", "xx"), entorno.crear()
    entorno.plan.repasar()
    assert entorno.gestor.get_agent(mala)["status"] == "needs_attention"
    assert entorno.plan.siguiente(mala) is None and entorno.plan.siguiente(buena)


def test_cambiar_y_borrar_tiene_efecto_sin_reiniciar(entorno) -> None:
    id_ = entorno.crear(valor=600)
    entorno.plan.repasar()
    entorno.gestor.update_agent(id_, config={"schedule_type": "interval", "schedule_value": 7200})
    entorno.plan.repasar()
    assert entorno.plan.siguiente(id_) - time.time() > 7000
    entorno.gestor.delete_agent(id_)
    entorno.plan.repasar()
    assert id_ not in entorno.plan.registered_agents


def test_en_pausa_espera_y_sale_al_acabar(entorno) -> None:
    id_ = entorno.crear()
    entorno.guardia.pausada = True
    vencer(entorno, id_)
    assert entorno.llamadas == 0
    entorno.guardia.pausada = False
    entorno.plan._check_due_agents()
    assert estados(entorno) == ["bien"]


def test_si_franky_empieza_a_mitad_se_aplaza_sin_contar_fallo(entorno) -> None:
    id_ = entorno.crear("una_vez", (dt.datetime.now() + dt.timedelta(hours=1)).isoformat())

    def a_medias(_):
        entorno.guardia.pausada = True
        entorno.guardia.comprobar()

    entorno.poner(a_medias)
    vencer(entorno, id_)
    assert estados(entorno) == ["aplazada"] and entorno.llamadas == 1
    assert entorno.registro.fallos(id_) == 0 and entorno.avisos == []
    entorno.guardia.pausada = False
    entorno.poner(lambda _: resultado("ahora sí"))
    entorno.plan._check_due_agents()
    assert estados(entorno) == ["bien", "aplazada"]


def test_una_vez_no_se_repite_ni_al_reiniciar(entorno) -> None:
    id_ = entorno.crear("una_vez", (dt.datetime.now() + dt.timedelta(hours=1)).isoformat())
    vencer(entorno, id_)
    entorno.plan.repasar()
    assert entorno.plan.siguiente(id_) is None
    assert entorno.gestor.get_agent(id_)["config"]["schedule_type"] == "manual"


def test_pausada_por_el_usuario_no_se_lanza(entorno) -> None:
    id_ = entorno.crear()
    entorno.gestor.pause_agent(id_)
    vencer(entorno, id_)
    assert entorno.llamadas == 0 and entorno.plan.siguiente(id_) > time.time()


# --- reintentos y fallos ----------------------------------------------------

def test_reintentos_contados_y_parada_tras_varios_fallos(entorno) -> None:
    id_ = entorno.crear()

    def falla(_):
        raise ConnectionError("Ollama no responde")

    entorno.poner(falla)
    for _ in range(5):
        vencer(entorno, id_)
    assert entorno.llamadas == entorno.cfg.intentos * entorno.cfg.max_fallos  # 9 y ni una más
    agente = entorno.gestor.get_agent(id_)
    assert agente["status"] == "needs_attention" and "3 fallos seguidos" in agente["summary_memory"]

    entorno.poner(lambda _: resultado("ya va"))
    entorno.gestor.resume_agent(id_)
    vencer(entorno, id_)
    assert estados(entorno)[0] == "bien" and entorno.registro.fallos(id_) == 0


def test_lo_que_no_tiene_arreglo_no_se_reintenta(entorno) -> None:
    id_ = entorno.crear()

    def falla(_):
        raise PermissionError("no")

    entorno.poner(falla)
    vencer(entorno, id_)
    assert entorno.llamadas == 1


def test_un_reintento_no_pierde_el_mensaje_del_usuario(entorno) -> None:
    id_ = entorno.crear()
    entorno.gestor.send_message(id_, "mira también esto")
    vistos = []

    def primero_falla(agente):
        pendientes = entorno.gestor.get_pending_messages(id_)
        vistos.append(len(pendientes))
        for m in pendientes:
            entorno.gestor.mark_message_delivered(m["id"])
        if len(vistos) == 1:
            raise ConnectionError("corte")
        return resultado("bien")

    entorno.poner(primero_falla)
    vencer(entorno, id_)
    assert vistos == [1, 1]


# --- los agentes nuevos -----------------------------------------------------

def test_el_nuevo_lo_hace_la_oficina_y_queda_el_detalle(entorno) -> None:
    id_ = entorno.crear(cerebro="internet")
    entorno.oficina.hacer = lambda t: resultado("x" * 5000)
    vencer(entorno, id_)
    assert entorno.llamadas == 0 and entorno.oficina.vistos == [("tarea", "", False, True)]
    [d] = entorno.registro.con_detalle(id_)
    assert d["detalle"] == "x" * 5000 and d["estado"] == "bien" and d["programada"] and d["archivos"] == ["a.md"] and d["modelos"] == {"kilo": 1}
    assert [(p["texto"], p["bien"]) for p in d["pasos"]] == [("Busca «botas»", True)]
    assert len(entorno.registro.ultimas()[0]["detalle"]) == 2000


def test_el_de_internet_no_espera_a_la_pausa_y_el_del_pc_si(entorno) -> None:
    entorno.guardia.pausada = True
    vencer(entorno, entorno.crear(cerebro="internet"))
    vencer(entorno, entorno.crear(cerebro="pc"))
    assert estados(entorno) == ["bien"]
    entorno.guardia.pausada = False
    entorno.plan._check_due_agents()
    assert estados(entorno) == ["bien", "bien"] and len(entorno.oficina.vistos) == 2


def test_el_de_internet_no_espera_a_que_acabe_el_del_pc(entorno) -> None:
    a = entorno.crear()
    h = en_marcha(entorno, a)
    esperar(lambda: entorno.llamadas == 1)
    vencer(entorno, entorno.crear(cerebro="internet"))
    assert estados(entorno) == ["bien", "en marcha"] and h.is_alive()
    ejecuciones.cancelar(a)
    h.join(5)


def test_sin_novedad_no_avisa(entorno) -> None:
    id_ = entorno.crear(cerebro="internet")
    entorno.oficina.hacer = lambda t: resultado("**SIN NOVEDAD.**")
    vencer(entorno, id_)
    assert estados(entorno) == ["igual"] and entorno.avisos == [] and entorno.registro.fallos(id_) == 0


def test_lanzarlo_ahora(entorno, monkeypatch) -> None:
    id_ = entorno.crear("manual", "", cerebro="internet")
    entorno.plan.lanzar(id_)
    assert estados(entorno) == ["bien"] and entorno.avisos == []  # lo estás viendo
    monkeypatch.setattr(au, "LARGA_S", -1)
    entorno.plan.lanzar(id_)
    assert entorno.avisos == [("tarea", "hecho por el nuevo")]  # ha tardado: puede que estés en otra cosa
    entorno.plan.lanzar(id_, "Ha aparecido luz.pdf", programada=True)
    assert entorno.oficina.vistos[-1][1] == "Ha aparecido luz.pdf" and entorno.registro.con_detalle(id_)[0]["causa"] == "Ha aparecido luz.pdf"
    entorno.plan.lanzar(id_)
    assert entorno.oficina.vistos[-1][1] == ""  # no se queda con la causa de antes
    entorno.gestor.start_tick(id_)
    with pytest.raises(ValueError):
        entorno.plan.lanzar(id_)


def test_lo_privado_que_leyo_se_recuerda(entorno) -> None:
    id_ = entorno.crear("manual", "", cerebro="internet")
    entorno.oficina.hacer = lambda t: setattr(t, "leyo_privado", True) or resultado("x")
    entorno.plan.lanzar(id_)
    entorno.plan.lanzar(id_)
    assert [v[2] for v in entorno.oficina.vistos] == [False, True]


def vigilante(entorno, cerebro="internet", **k):
    entorno.oficina.novedad = SimpleNamespace(causa="Ha aparecido luz.pdf")
    return entorno.crear("carpeta", "C:/Descargas", cerebro=cerebro, **k)


def test_el_que_vigila_trabaja_solo_si_hay_algo_nuevo(entorno) -> None:
    id_ = vigilante(entorno)
    novedad, entorno.oficina.novedad = entorno.oficina.novedad, None
    vencer(entorno, id_)
    assert estados(entorno) == [] and entorno.plan.siguiente(id_) - time.time() < 20
    entorno.oficina.novedad = novedad
    entorno.oficina.hacer = lambda t: t.movidos.append("C:/Descargas/2026 luz.pdf") or resultado("Archivada")
    vencer(entorno, id_)
    assert estados(entorno) == ["bien"] and entorno.oficina.vistos[0][1] == "Ha aparecido luz.pdf" and entorno.avisos == [("tarea", "Archivada")]
    assert entorno.oficina.dado_por_visto == [(id_, "carpeta", "C:/Descargas", novedad, ["a.md", "C:/Descargas/2026 luz.pdf"])]


def test_lo_nuevo_sigue_pendiente_si_falla_y_no_insiste_enseguida(entorno) -> None:
    id_ = vigilante(entorno)

    def falla(_):
        raise PermissionError("no")

    entorno.oficina.hacer = falla
    vencer(entorno, id_)
    assert estados(entorno) == ["error"] and entorno.oficina.dado_por_visto == [] and entorno.plan.siguiente(id_) - time.time() > 590
    vencer(entorno, id_)
    vencer(entorno, id_)
    assert entorno.gestor.get_agent(id_)["status"] == "needs_attention"


def test_el_que_vigila_con_el_modelo_del_pc_espera_a_la_pausa(entorno) -> None:
    id_ = vigilante(entorno, "pc")
    entorno.guardia.pausada = True
    vencer(entorno, id_)
    assert estados(entorno) == []
    entorno.guardia.pausada = False
    entorno.plan._check_due_agents()
    assert estados(entorno) == ["bien"]


def test_vigilando_no_trabaja_sin_fin(entorno, monkeypatch) -> None:
    monkeypatch.setattr(au.vigias, "MAX_DIA", 3)
    id_ = vigilante(entorno)
    for _ in range(6):
        vencer(entorno, id_)
    assert estados(entorno) == ["bien"] * 3 and len(entorno.oficina.avisos) == 1 and "3 veces" in entorno.oficina.avisos[0][1]


def test_cada_cuanto_se_mira_una_pagina(entorno) -> None:
    ids = {c: entorno.crear("web", "https://a.example", cerebro="internet", cada_s=c) for c in (1, 7200, None, "x")}
    entorno.plan.repasar()
    assert all(entorno.plan.siguiente(id_) <= time.time() for id_ in ids.values())  # la primera vez, ya: para saber cómo está
    for c, id_ in ids.items():
        vencer(entorno, id_)
        assert round(entorno.plan.siguiente(id_) - time.time(), -1) == {1: 900, 7200: 7200}.get(c, 3600)
    entorno.registro.poner_vigia(ids[7200], "web|https://a.example", {})
    entorno.plan.register_agent(ids[7200])  # otro arranque
    assert entorno.plan.siguiente(ids[7200]) - time.time() > 7000


def test_uno_de_los_de_antes_no_vigila_nada(entorno) -> None:
    id_ = entorno.crear("carpeta", "C:/Descargas")
    entorno.plan.repasar()
    assert entorno.plan.siguiente(id_) is None


def test_borrar_el_historial_de_uno(entorno) -> None:
    a, b = entorno.crear(cerebro="internet"), entorno.crear(cerebro="internet")
    entorno.plan.lanzar(a)
    entorno.plan.lanzar(b)
    entorno.registro.olvidar(a)
    assert entorno.registro.con_detalle(a) == [] and len(entorno.registro.con_detalle(b)) == 1 and len(entorno.registro.ultimas()) == 1


def test_cada_una_en_su_hilo_y_al_cerrar_se_apuntan(entorno, monkeypatch) -> None:
    monkeypatch.undo()
    a, b = entorno.crear(cerebro="internet"), entorno.crear(cerebro="internet")
    juntas = threading.Barrier(2, timeout=5)

    def sin_fin(t):
        juntas.wait()
        while True:
            t.dormir(1)

    entorno.oficina.hacer = sin_fin
    au.instalar(entorno.cfg, entorno.guardia, entorno.registro, avisar=lambda *a: None, oficina=entorno.oficina)
    try:
        entorno.plan.lanzar(a)
        entorno.plan.lanzar(b)
        esperar(lambda: juntas.broken or len(entorno.oficina.vistos) == 2)
        time.sleep(0.2)
        entorno.plan.stop(timeout=5)
        assert estados(entorno) == ["cancelada", "cancelada"]
    finally:
        from openjarvis.agents.executor import AgentExecutor

        for n in ("execute_tick", "_run_with_retries", "_finalize_tick", "_set_activity"):
            setattr(AgentExecutor, n, getattr(AgentExecutor, n)._jarvis_original)


# --- cancelar y límites -----------------------------------------------------

def en_marcha(entorno, id_):
    """Lanza la tarea en otro hilo con un agente que no acaba nunca."""
    def sin_fin(_):
        while True:
            ejecuciones.actual().comprobar()
            time.sleep(0.01)

    entorno.poner(sin_fin)
    h = threading.Thread(target=entorno.ejecutor.execute_tick, args=(id_,), daemon=True)
    h.start()
    return h


def test_cancelar_para_de_verdad_y_conserva_lo_anterior(entorno) -> None:
    id_ = entorno.crear()
    entorno.gestor.update_summary_memory(id_, "resultado de ayer")
    h = en_marcha(entorno, id_)
    esperar(lambda: entorno.llamadas)
    assert ejecuciones.cancelar(id_)
    h.join(5)
    assert not h.is_alive() and estados(entorno) == ["cancelada"] and entorno.llamadas == 1
    agente = entorno.gestor.get_agent(id_)
    assert agente["status"] == "idle" and agente["summary_memory"] == "resultado de ayer"
    assert not ejecuciones.cancelar(id_)


def test_tiempo_maximo(entorno) -> None:
    id_ = entorno.crear(timeout_seconds=0.1)
    h = en_marcha(entorno, id_)
    h.join(5)
    assert not h.is_alive() and estados(entorno) == ["error"]


def test_una_cada_vez_y_la_que_espera_tambien_se_cancela(entorno) -> None:
    a, b = entorno.crear(), entorno.crear()
    ha = en_marcha(entorno, a)
    esperar(lambda: entorno.llamadas == 1)
    hb = threading.Thread(target=entorno.ejecutor.execute_tick, args=(b,), daemon=True)
    hb.start()
    esperar(lambda: ejecuciones.de_agente(b))
    time.sleep(0.2)
    assert entorno.llamadas == 1
    ejecuciones.cancelar(b)
    hb.join(5)
    assert not hb.is_alive() and ha.is_alive() and entorno.llamadas == 1
    ejecuciones.cancelar(a)
    ha.join(5)


def test_borrada_a_medias_no_resucita(entorno) -> None:
    id_ = entorno.crear()
    entorno.plan.repasar()
    h = en_marcha(entorno, id_)
    esperar(lambda: entorno.llamadas)
    entorno.gestor.delete_agent(id_)
    entorno.plan.repasar()
    h.join(5)
    assert not h.is_alive() and entorno.gestor.get_agent(id_)["status"] == "archived"


def test_corta_una_respuesta_del_modelo_a_medias() -> None:
    """El modelo puede tardar minutos en contestar: cancelar no espera a que acabe."""
    recibida, soltar = threading.Event(), threading.Event()

    class Colgado(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            recibida.set()
            soltar.wait(20)

        def log_message(self, *_: object) -> None: ...

    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Colgado)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    class Motor:
        def __init__(self) -> None:
            self._client = httpx.Client(base_url=f"http://127.0.0.1:{s.server_port}", timeout=60)

        def generate(self, *_: object, **__: object):
            return self._client.post("/api/chat", json={}).json()

    motor = pausa.crear_motor_con_guardia(Motor, GuardiaFalsa())()
    salida = []

    def agente() -> None:
        with ejecuciones.abrir("x"):
            try:
                motor.generate()
            except ejecuciones.EjecucionCancelada as exc:
                salida.append(exc)

    h = threading.Thread(target=agente, daemon=True)
    h.start()
    assert recibida.wait(5)
    inicio = time.monotonic()
    ejecuciones.cancelar("x")
    h.join(5)
    soltar.set()
    s.shutdown()
    assert salida and time.monotonic() - inicio < 2
    assert not motor._client.is_closed  # el del chat sigue abierto


# --- permisos y herramientas ------------------------------------------------

def test_una_tarea_no_puede_crear_tareas_ni_actuar_cancelada() -> None:
    anotado = []
    control = permisos.Control(permisos.Politica(JarvisConfig()), SimpleNamespace(confirmar=lambda *_: True),
                               SimpleNamespace(anotar=lambda *a: anotado.append(a[2])))
    ejecutor = SimpleNamespace(_agent_id="x", _tools={n: object() for n in ("programar_tarea", "think")})

    def pedir(nombre):
        return control.ejecutar(ejecutor, SimpleNamespace(name=nombre, arguments="{}"), lambda *_: pytest.fail("ejecutada"))

    with ejecuciones.abrir("x") as testigo:
        assert not pedir("programar_tarea").success
        testigo.cancelar("prueba")
        assert "cancelado" in pedir("think").content
    assert anotado == ["denegado: una tarea no puede gestionar tareas"]


def test_cancelar_deja_de_esperar_el_permiso(tmp_path) -> None:
    confirmador = permisos.ConfirmadorCola(60, db_path=str(tmp_path / "c.db"), cada_s=0.01)
    with ejecuciones.abrir("x") as testigo:
        threading.Timer(0.2, testigo.cancelar, ("prueba",)).start()
        inicio = time.monotonic()
        assert confirmador.confirmar("powershell", {"orden": "dir"}, "m") is False
    assert time.monotonic() - inicio < 3


@pytest.mark.parametrize(("texto", "esperado"), [
    ("diario 08:00", ("cron", "0 8 * * *")), ("todos los días a las 8:05", ("cron", "5 8 * * *")),
    ("lunes, miércoles y domingo 20:30", ("cron", "30 20 * * 1,3,7")), ("cada 30 min", ("interval", "1800")),
    ("Cada 2 horas", ("interval", "7200")), ("en 10 minutos", ("una_vez", "2026-12-14T10:10:00")),
    ("2026-12-24 18:00", ("una_vez", "2026-12-24T18:00:00"))])
def test_entiende_cuando(texto, esperado) -> None:
    assert tareas.interpretar(texto, AHORA) == esperado


@pytest.mark.parametrize("texto", ["mañana", "diario 25:00", "lunnes 08:00", "2026-12-01 08:00", "2026-02-30 08:00", ""])
def test_no_adivina(texto) -> None:
    with pytest.raises(ErrorHerramienta):
        tareas.interpretar(texto, AHORA)


def test_programar_listar_y_borrar(entorno, tmp_path) -> None:
    assert "en marcha" in tareas.ListarTareas().execute().content  # sin servidor lo dice, no finge
    docs = tmp_path / "Docs"
    docs.mkdir()
    entorno.oficina.cfg = JarvisConfig(permisos=PermisosConfig(rutas_lectura=[str(docs)], rutas_escritura=[str(docs)]), agentes=AgentesConfig(carpeta=str(docs / "J")))
    entorno.plan.start()
    r = tareas.ProgramarTarea().execute(nombre="Tiempo", que_hacer="Mira qué tiempo hará", cuando="diario 08:00", solo_internet=True)
    assert r.success, r.content
    r = tareas.ProgramarTarea().execute(nombre="Correo", que_hacer="Resume mi correo", cuando="cada 1 h")  # no dice con qué: el del PC
    assert r.success, r.content
    config = {a["name"]: a["config"] for a in entorno.gestor.list_agents()}
    assert (config["Tiempo"]["cerebro"], config["Tiempo"]["usa"], config["Tiempo"]["carpetas"]) == ("internet", ["web"], [])
    assert (config["Correo"]["cerebro"], config["Correo"]["usa"], config["Correo"]["carpetas"]) == ("pc", ["correo", "web"], [str(docs)])
    entorno.gestor.create_agent("Ojo", "orchestrator", {"cerebro": "internet", "instruction": "x", "schedule_type": "web", "schedule_value": "https://a.example/"})
    lista = tareas.ListarTareas().execute().content
    assert "Tiempo: próxima" in lista and "Ojo: vigila la página https://a.example/" in lista
    r = tareas.ProgramarTarea().execute(nombre="x", que_hacer="y", cuando="cada 1 min")
    assert not r.success and "El intervalo mínimo" in r.content
    assert not tareas.CancelarTarea().execute(nombre="otra").success
    entorno.plan.lanzar(next(a["id"] for a in entorno.gestor.list_agents() if a["name"] == "Correo"))
    assert entorno.registro.ultimas()
    assert tareas.CancelarTarea().execute(nombre="correo").success
    assert {a["name"] for a in entorno.gestor.list_agents()} == {"Tiempo", "Ojo"} and entorno.registro.ultimas() == []


@pytest.mark.parametrize(("dice", "internet"), [(True, True), ("true", True), ("Sí", True), (False, False), ("false", False), (None, False), ("quizá", False)])
def test_al_programar_dice_quien_lo_vera(dice, internet) -> None:
    texto = permisos.describir("programar_tarea", {"nombre": "a", "cuando": "diario 08:00", "que_hacer": "b", "solo_internet": dice})
    assert ("modelos gratis de Internet" in texto) is internet and ("modelo de tu PC" in texto) is not internet


def test_al_arrancar_lo_que_quedo_a_medias_sale_como_interrumpido(tmp_path) -> None:
    r = au.Registro(tmp_path / "a.db")
    r.empezar("x", "tarea", True)
    r.cerrar()
    r = au.Registro(tmp_path / "a.db")
    assert r.ultimas()[0]["estado"] == "interrumpida"
    r.cerrar()
