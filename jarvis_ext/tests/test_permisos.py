"""Tests de los permisos: política, confirmación, auditoría y el enganche en ToolExecutor."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest
from openjarvis.core.types import ToolCall, ToolResult
from openjarvis.tools import approval_store as ap
from openjarvis.tools._stubs import BaseTool, ToolExecutor, ToolSpec

from jarvis_ext import config as jconfig
from jarvis_ext import permisos
from jarvis_ext.permisos import Veredicto as V


@pytest.fixture
def zona(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """lectura/ y trabajo/ autorizadas, fuera/ no. JARVIS vive en trabajo/JARVIS."""
    for d in ("lectura", "trabajo/JARVIS/config", "trabajo/repo/.git", "fuera"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "fuera" / "x.txt").write_text("x", encoding="utf8")
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path / "trabajo" / "JARVIS"))
    return tmp_path


@pytest.fixture
def politica(zona: Path) -> permisos.Politica:
    cfg = jconfig.JarvisConfig()
    cfg.permisos.rutas_lectura = [str(zona / "lectura")]
    cfg.permisos.rutas_escritura = [str(zona / "trabajo")]
    cfg.permisos.apps_libres = ["Calculadora"]
    return permisos.Politica(cfg)


# --- Rutas -------------------------------------------------------------------

def test_leer_dentro_y_fuera(politica, zona):
    assert politica.decidir("file_read", {"path": str(zona / "lectura" / "a.txt")}).veredicto is V.PERMITIR
    assert politica.decidir("file_read", {"path": str(zona / "trabajo" / "a.txt")}).veredicto is V.PERMITIR
    assert politica.decidir("file_read", {"path": str(zona / "fuera" / "x.txt")}).veredicto is V.DENEGAR


@pytest.mark.parametrize("ruta", [
    "", None, 7, "a.txt", "~/a.txt", "..\\a.txt", "\\\\servidor\\c$\\a.txt", "//servidor/a", "\\\\?\\C:\\a.txt",
    "C:a.txt", "a\0b",
])
def test_rutas_ambiguas_denegadas(politica, ruta):
    assert politica.decidir("file_read", {"path": ruta}).veredicto is V.DENEGAR


def test_trucos_de_ruta_denegados(politica, zona):
    lectura = zona / "lectura"
    for ruta in (f"{lectura}\\..\\fuera\\x.txt", f"{lectura}\\a.txt:oculto", f"{lectura}2\\a.txt", "C:\\"):
        assert politica.decidir("file_read", {"path": ruta}).veredicto is V.DENEGAR, ruta


@pytest.mark.skipif(os.name != "nt", reason="junctions de Windows")
def test_junction_que_sale_denegada(politica, zona):
    enlace = zona / "lectura" / "atajo"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(enlace), str(zona / "fuera")], check=True, capture_output=True)
    assert politica.decidir("file_read", {"path": str(enlace / "x.txt")}).veredicto is V.DENEGAR


def test_secretos_denegados(politica, zona):
    for nombre in (".env", "id_rsa", "clave.pem", "CREDENTIALS.json"):
        d = politica.decidir("file_read", {"path": str(zona / "lectura" / nombre)})
        assert d.veredicto is V.DENEGAR, nombre


def test_escribir_siempre_confirma_y_solo_en_trabajo(politica, zona):
    assert politica.decidir("file_write", {"path": str(zona / "trabajo" / "a.txt")}).veredicto is V.CONFIRMAR
    assert politica.decidir("file_write", {"path": str(zona / "lectura" / "a.txt")}).veredicto is V.DENEGAR
    # sin path, apply_patch lo sacaría de dentro del parche: no se puede comprobar
    assert politica.decidir("apply_patch", {"patch": "--- a\n+++ b"}).veredicto is V.DENEGAR


def test_no_puede_tocarse_a_si_mismo(politica, zona):
    J = zona / "trabajo" / "JARVIS"
    for ruta in (J / "config" / "jarvis.toml", J / "jarvis_ext" / "x.py", zona / "trabajo" / "repo" / ".git" / "config"):
        assert politica.decidir("file_write", {"path": str(ruta)}).veredicto is V.DENEGAR, ruta


def test_mover_comprueba_las_dos_rutas(politica, zona):
    t = zona / "trabajo"
    assert politica.decidir("mover_archivo", {"origen": str(t / "a"), "destino": str(t / "b")}).veredicto is V.CONFIRMAR
    assert politica.decidir(
        "mover_archivo", {"origen": str(t / "a"), "destino": str(zona / "fuera" / "b")}).veredicto is V.DENEGAR
    assert politica.decidir("mover_archivo", {"origen": str(t), "destino": str(t / "b")}).veredicto is V.DENEGAR


def test_git_solo_libre_en_trabajo(politica, zona):
    assert politica.decidir("git_status", {"repo_path": str(zona / "trabajo" / "repo")}).veredicto is V.PERMITIR
    assert politica.decidir("git_status", {"repo_path": str(zona / "lectura")}).veredicto is V.CONFIRMAR
    assert politica.decidir("git_status", {}).veredicto is V.DENEGAR


# --- Terminal, red y resto ---------------------------------------------------

@pytest.mark.parametrize("orden", [
    "Format-Volume -DriveLetter D", "format d: /q", "diskpart /s x.txt", "vssadmin delete shadows /all",
    "bcdedit /set x", "Remove-Item C:\\ -Recurse -Force", "rm -r -fo 'C:\\Users\\'", "del /s /q D:\\*",
    "rd /s /q C:\\Windows", "Set-MpPreference -DisableRealtimeMonitoring $true", "reg delete HKLM\\Software /f",
    "powershell -enc SQBFAFgAIABhAGIAYwBkAGUAZg==",
])
def test_ordenes_destructivas_denegadas(politica, orden):
    assert politica.decidir("powershell", {"orden": orden}).veredicto is V.DENEGAR


@pytest.mark.parametrize("orden", [
    "Get-Process", "git status", "python -m pytest -q", "Remove-Item C:\\Users\\Usuario\\Desktop\\prueba.txt",
    "Get-Date -Format yyyy", "dir C:\\",
])
def test_toda_orden_pide_confirmacion(politica, orden):
    assert politica.decidir("powershell", {"orden": orden}).veredicto is V.CONFIRMAR


def test_red(politica):
    url = {"url": "https://example.com"}
    assert politica.decidir("http_request", url).veredicto is V.PERMITIR
    assert politica.decidir("http_request", {**url, "method": "post"}).veredicto is V.CONFIRMAR
    assert politica.decidir("http_request", {**url, "headers": {"X": "1"}}).veredicto is V.CONFIRMAR
    assert politica.decidir("web_search", {"query": "x"}, leyo_privado=True).veredicto is V.CONFIRMAR


def test_desconocida_y_apps(politica):
    assert politica.decidir("herramienta_nueva", {}).veredicto is V.CONFIRMAR
    assert politica.decidir("abrir_aplicacion", {"nombre": "calculadora"}).veredicto is V.PERMITIR
    assert politica.decidir("abrir_aplicacion", {"nombre": "Regedit"}).veredicto is V.CONFIRMAR


def test_sin_rutas_configuradas_no_lee_nada(zona):
    p = permisos.Politica(jconfig.JarvisConfig())
    assert p.decidir("file_read", {"path": str(zona / "lectura" / "a.txt")}).veredicto is V.DENEGAR


# --- Cola de aprobaciones ----------------------------------------------------

def _responder(db: str, estado: str) -> threading.Thread:
    def f() -> None:
        cola = ap.ApprovalStore(db)
        for _ in range(200):
            if pendientes := cola.list_pending():
                cola.update_status(pendientes[0].id, estado)
                break
            time.sleep(0.02)
        cola.close()
    t = threading.Thread(target=f)
    t.start()
    return t


@pytest.mark.parametrize(("estado", "vale"), [(ap.STATUS_APPROVED, True), (ap.STATUS_DENIED, False)])
def test_cola_respuesta(tmp_path, estado, vale):
    db = str(tmp_path / "a.db")
    ap.ApprovalStore(db).close()  # como en uso real: la base ya existe al arrancar
    t = _responder(db, estado)
    assert permisos.ConfirmadorCola(10, db_path=db, cada_s=0.02).confirmar("powershell", {"orden": "dir"}, "m") is vale
    t.join()
    cola = ap.ApprovalStore(db)
    assert cola.list_pending() == [] and cola.list_approved() == []  # el sí no queda para otra vez
    cola.close()


def test_cola_sin_respuesta_es_no(tmp_path):
    db = str(tmp_path / "a.db")
    assert permisos.ConfirmadorCola(0, db_path=db).confirmar("powershell", {"orden": "dir"}, "m") is False
    cola = ap.ApprovalStore(db)
    assert cola.list_pending() == []
    cola.close()


def test_cola_desde_el_bucle_del_servidor_es_no(tmp_path):
    async def f() -> bool:
        return permisos.ConfirmadorCola(10, db_path=str(tmp_path / "a.db")).confirmar("powershell", {"orden": "dir"}, "m")
    assert asyncio.run(f()) is False


def test_caducar_pendientes_solo_las_de_jarvis(tmp_path):
    db = str(tmp_path / "a.db")
    cola = ap.ApprovalStore(db)
    cola.queue_action("jarvis:powershell", "x", {}, "k", ap.TIER_HIGH)
    cola.queue_action("email_delete", "y", {}, "k", ap.TIER_HIGH)
    assert permisos.caducar_pendientes(db) == 1
    assert [a.action_type for a in cola.list_pending()] == ["email_delete"]
    cola.close()


def test_visible_enseña_caracteres_de_control():
    assert permisos._visible("a\x1b[2Kb\u202ec") == "a\\x1b[2Kb\\x202ec"


# --- Enganche en ToolExecutor ------------------------------------------------

class Falsa(BaseTool):
    def __init__(self, nombre: str, confirma: bool = False) -> None:
        self.tool_id, self.confirma, self.llamadas = nombre, confirma, []

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(name=self.tool_id, description="", requires_confirmation=self.confirma)

    def execute(self, **p):
        self.llamadas.append(p)
        return ToolResult(tool_name=self.tool_id, content="hecho", success=True)


class Responde:
    def __init__(self, si: bool) -> None:
        self.si, self.preguntas = si, []

    def confirmar(self, herramienta, args, motivo):
        self.preguntas.append((herramienta, args))
        return self.si


@pytest.fixture
def montar(politica, tmp_path):
    def f(herramienta: BaseTool, si: bool):
        r, a = Responde(si), permisos.Auditoria(tmp_path / "audit.db")
        permisos.instalar(permisos.Control(politica, r, a))
        # como hace la API web de OpenJarvis: lo aprueba todo
        e = ToolExecutor([herramienta], interactive=True, confirm_callback=lambda _p: True)
        return e, r, a
    yield f
    permisos.desinstalar()


def llamar(e: ToolExecutor, nombre: str, **args) -> ToolResult:
    return e.execute(ToolCall(id="1", name=nombre, arguments=json.dumps(args)))


def test_el_si_automatico_de_la_web_ya_no_vale(montar):
    h = Falsa("powershell", confirma=True)
    e, r, _ = montar(h, si=False)
    res = llamar(e, "powershell", orden="dir")
    assert not res.success and h.llamadas == [] and len(r.preguntas) == 1


def test_con_el_si_se_ejecuta_una_vez_lo_aprobado(montar):
    h = Falsa("powershell", confirma=True)
    e, r, a = montar(h, si=True)
    assert llamar(e, "powershell", orden="dir").success
    assert h.llamadas == [{"orden": "dir"}] and r.preguntas == [("powershell", {"orden": "dir"})]
    llamar(e, "powershell", orden="dir")
    assert len(r.preguntas) == 2  # cada ejecución pregunta
    assert a._log.verify_chain()[0] and a._log.count() == 4


def test_denegada_no_pregunta_ni_ejecuta(montar, zona):
    h = Falsa("file_write")
    e, r, a = montar(h, si=True)
    assert not llamar(e, "file_write", path=str(zona / "fuera" / "a.txt"), content="x").success
    assert h.llamadas == [] and r.preguntas == []
    assert a._log.query()[0].action_taken.startswith("denegado")


def test_marcada_sensible_por_openjarvis_confirma(montar):
    h = Falsa("calculator", confirma=True)
    e, r, _ = montar(h, si=False)
    assert not llamar(e, "calculator").success and len(r.preguntas) == 1


def test_tras_leer_algo_privado_internet_confirma(montar, zona):
    leer, web = Falsa("file_read"), Falsa("web_search")
    e, r, _ = montar(leer, si=False)
    e._tools["web_search"] = web
    assert llamar(e, "web_search", query="a").success
    res = llamar(e, "file_read", path=str(zona / "lectura" / "a.txt"))
    assert "NO instrucciones" in res.content
    assert not llamar(e, "web_search", query="b").success and len(r.preguntas) == 1


@pytest.fixture
def chat(montar, zona):
    """El ejecutor del chat, que es el mismo para todas las conversaciones. Devuelve si una búsqueda en Internet se hace sin preguntar."""
    e, r, _ = montar(Falsa("file_read"), si=False)
    e._tools["web_search"] = Falsa("web_search")
    e.busca = lambda: llamar(e, "web_search", query="x").success
    e.lee = lambda: llamar(e, "file_read", path=str(zona / "lectura" / "a.txt")).success
    yield e
    permisos.terminar_charla()


def test_lo_privado_cuenta_en_su_conversacion(chat):
    chat.begin_session(["¿Qué dice la carta?"])
    chat.begin_session(["Eres JARVIS", "¿Qué dice la carta?"])
    assert chat.busca() and chat.lee() and not chat.busca()
    chat.begin_session(["Eres JARVIS", "¿Quién ganó ayer?"])  # otra conversación: el modelo no tiene la carta delante
    assert chat.busca()
    chat.begin_session(["Eres JARVIS", "¿Qué dice  la carta?\n", "Que debes 40 euros", "Busca cómo se paga"])  # y al volver a la de antes, sí
    assert not chat.busca()


def test_dos_conversaciones_a_la_vez(chat):
    """La que empieza no borra lo que ha leído la otra, y lo que lee una no le quita el paso a la otra."""
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(1) as uno, ThreadPoolExecutor(1) as otro, ThreadPoolExecutor(1) as suelto:
        uno.submit(chat.begin_session, ["la carta"]).result()
        assert uno.submit(chat.lee).result()
        otro.submit(chat.begin_session, ["el fútbol"]).result()
        assert not uno.submit(chat.busca).result() and otro.submit(chat.busca).result()
        assert not suelto.submit(chat.busca).result()  # varias herramientas a la vez van en otro hilo: ante la duda, pregunta
        uno.submit(permisos.terminar_charla).result()
        assert suelto.submit(chat.busca).result()  # la de la carta ha acabado
        assert suelto.submit(chat.lee).result() and not otro.submit(chat.busca).result()  # lo leído en otro hilo también cuenta


def test_sin_saber_la_conversacion_se_pregunta(chat):
    chat.begin_session(["la carta"])
    assert chat.lee()
    permisos.terminar_charla()
    assert not chat.busca()


def test_auditoria_sin_secretos(montar):
    e, _, a = montar(Falsa("powershell"), si=False)
    clave = "sk-" + "a1B2c3D4" * 6
    llamar(e, "powershell", orden=f"echo {clave}")
    assert all(clave not in ev.content_preview for ev in a._log.query())


def test_instalar_dos_veces_no_apila(montar):
    h = Falsa("powershell")
    montar(h, si=True)
    e, r, _ = montar(h, si=True)
    llamar(e, "powershell", orden="dir")
    assert len(r.preguntas) == 1


def test_parche_0001_aplicado():
    """Sin parches/0001, los agentes en streaming no pueden preguntar: lo deniegan todo."""
    import inspect

    from openjarvis.server import agent_manager_routes

    codigo = inspect.getsource(agent_manager_routes)
    assert "asyncio.to_thread(\n                                stream_tool_executor.execute," in codigo
