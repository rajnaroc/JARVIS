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
from jarvis_ext.config import AutomatizacionConfig, JarvisConfig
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


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    import openjarvis.agents.scheduler as modulo
    from openjarvis.agents.executor import AgentExecutor
    from openjarvis.agents.manager import AgentManager
    from openjarvis.core.events import EventBus

    monkeypatch.setattr(modulo, "AgentScheduler", modulo.AgentScheduler)
    for n in ("execute_tick", "_run_with_retries", "_finalize_tick", "_set_activity", "_invoke_agent"):
        monkeypatch.setattr(AgentExecutor, n, getattr(AgentExecutor, n))
    cfg = AutomatizacionConfig(espera_reintento_s=0.01, max_minutos=1)
    guardia, registro, avisos = GuardiaFalsa(), au.Registro(tmp_path / "a.db"), []
    au.instalar(cfg, guardia, registro, avisar=lambda *a: avisos.append(a))
    gestor, bus = AgentManager(tmp_path / "agentes.db"), EventBus()
    ejecutor = AgentExecutor(gestor, bus)
    e = SimpleNamespace(cfg=cfg, guardia=guardia, registro=registro, avisos=avisos, gestor=gestor, ejecutor=ejecutor,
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


def test_programar_listar_y_borrar(entorno) -> None:
    assert "en marcha" in tareas.ListarTareas().execute().content  # sin servidor lo dice, no finge
    entorno.plan.start()
    r = tareas.ProgramarTarea().execute(nombre="Agua", que_hacer="Recuérdale beber agua", cuando="cada 1 h")
    assert r.success, r.content
    agente = entorno.gestor.list_agents()[0]
    assert not permisos.GESTION_TAREAS & set(agente["config"]["tools"])
    assert "Agua: próxima" in tareas.ListarTareas().execute().content
    assert not tareas.ProgramarTarea().execute(nombre="x", que_hacer="y", cuando="cada 1 min").success
    assert not tareas.CancelarTarea().execute(nombre="otra").success
    assert tareas.CancelarTarea().execute(nombre="agua").success
    assert entorno.gestor.list_agents() == []


def test_al_arrancar_lo_que_quedo_a_medias_sale_como_interrumpido(tmp_path) -> None:
    r = au.Registro(tmp_path / "a.db")
    r.empezar("x", "tarea", True)
    r.cerrar()
    r = au.Registro(tmp_path / "a.db")
    assert r.ultimas()[0]["estado"] == "interrumpida"
    r.cerrar()
