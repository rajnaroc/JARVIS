"""Programar, de principio a fin: el OpenCode de verdad con un modelo de mentira que hace lo que dice el guion."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.responses import StreamingResponse

from jarvis_ext import blindaje, freellmapi, remoto
from jarvis_ext.config import FreeLLMAPIConfig, ProgramarConfig
from jarvis_ext.nube import Contador
from jarvis_ext.programar import encargos, modelos, motor, rutas, servidor

pytestmark = pytest.mark.skipif(not motor.programa().is_file(), reason="OpenCode no está instalado")
CLAVE = "clave-de-mentira-de-freellmapi"


class Servidor:
    """Una aplicación FastAPI en su hilo y en un puerto libre."""

    def __init__(self, app: FastAPI) -> None:
        self._s = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error", lifespan="off"))
        self._h = threading.Thread(target=self._s.run, daemon=True)
        self._h.start()
        while not self._s.started:
            time.sleep(0.01)
        self.url = f"http://127.0.0.1:{self._s.servers[0].sockets[0].getsockname()[1]}"

    def cerrar(self) -> None:
        self._s.should_exit = self._s.force_exit = True
        self._h.join(5)


class Banco:
    """FreeLLMAPI de mentira + las rutas de JARVIS + OpenCode, todo en carpetas temporales."""

    def __init__(self, tmp: Path, **cfg: Any) -> None:
        self.guion: list[Any] = []  # texto, lista de (herramienta, argumentos) o un número de error
        self.recibido: list[dict[str, Any]] = []
        self.preguntas: list[tuple[str, dict[str, Any]]] = []
        self.contesta: Callable[[str, dict[str, Any]], bool] = lambda h, a: True
        self.auditoria: list[tuple[str, str]] = []
        self.avisos: list[tuple[str, str]] = []
        self.entrena: Path | None = None
        self.tmp, self.proyectos = tmp, tmp / "proyectos"
        self.proyectos.mkdir(exist_ok=True)
        self.cfg = ProgramarConfig(**{"activo": True, "carpeta": str(self.proyectos), "modelos": ["uno", "dos"], "espera_cupo_s": 1, **cfg})
        self.falso = Servidor(self._freellmapi())
        self.abrir()

    def _freellmapi(self) -> FastAPI:
        app = FastAPI()

        @app.post("/v1/chat/completions")
        async def chat(r: Request) -> Any:
            assert r.headers["authorization"] == f"Bearer {CLAVE}"
            self.recibido.append(await r.json())
            paso = self.guion.pop(0) if self.guion else "fin"
            if callable(paso):
                paso = paso()
            if isinstance(paso, int):
                return Response(json.dumps({"error": {"message": "sin cupo"}}), paso, media_type="application/json")
            n = len(self.recibido)
            if isinstance(paso, str):
                delta, fin = {"role": "assistant", "content": paso}, "stop"
            else:
                delta, fin = {"role": "assistant", "tool_calls": [
                    {"index": i, "id": f"c{n}_{i}", "type": "function", "function": {"name": h, "arguments": json.dumps(a)}}
                    for i, (h, a) in enumerate(paso)]}, "tool_calls"

            def trozos() -> Any:
                for d, f in ((delta, None), ({}, fin)):
                    yield "data: " + json.dumps({"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "m",
                                                 "choices": [{"index": 0, "delta": d, "finish_reason": f}]}) + "\n\n"
                yield "data: [DONE]\n\n"

            return StreamingResponse(trozos(), media_type="text/event-stream", headers={"x-routed-via": f"prueba/{self.recibido[-1]['model']}"})

        return app

    def abrir(self) -> None:
        """Como al abrir JARVIS: las mismas carpetas, todo lo demás nuevo."""
        self.archivo = encargos.Archivo(self.tmp / "programar.db")
        self.taller = encargos.Taller(self.cfg, self.tmp / "casa", self.archivo, self, self, entrenando=lambda: self.entrena,
                                      problema=lambda: self.reparto.problema(), avisar=lambda t, x: self.avisos.append((t, x)))
        self.reparto = modelos.Reparto(self.cfg, FreeLLMAPIConfig(activa=True, proveedores=["*"]), Contador(self.tmp / "c.json", self.cfg.max_dia),
                                       freellmapi.Bloqueo(self.tmp / "b.json"))
        app, router = FastAPI(), APIRouter(prefix="/v1/jarvis")
        rutas.anadir_rutas(router, self.taller, self.reparto)
        app.include_router(router)
        self.dispositivos = remoto.Dispositivos(self.tmp / "d.db")
        app.add_middleware(remoto.Puerta, dispositivos=self.dispositivos, nombres=lambda: frozenset({"pc.red.ts.net"}))
        self.jarvis = Servidor(app)
        self.base = f"{self.jarvis.url}/v1/jarvis/programar"
        self.web = httpx.Client(timeout=30, trust_env=False)

    def cerrar(self) -> None:
        self.web.close()
        self.taller.cerrar()
        self.jarvis.cerrar()
        self.dispositivos.cerrar()

    # Hace de confirmador y de auditoría.
    def confirmar(self, herramienta: str, args: dict[str, Any], motivo: str) -> bool:
        self.preguntas.append((herramienta, args))
        return self.contesta(herramienta, args)

    def anotar(self, herramienta: str, args: dict[str, Any], decision: str, agente: str = "") -> None:
        self.auditoria.append((herramienta, decision))

    # Atajos
    def pedir(self, ruta: str, codigo: int = 200, **cuerpo: Any) -> Any:
        r = self.web.post(self.base + ruta, json=cuerpo)
        assert r.status_code == codigo, r.text
        return r.json() if codigo == 200 else r.json()["detail"]

    def ver(self, ruta: str = "", **k: Any) -> httpx.Response:
        return self.web.get(self.base + ruta, **k)

    def espera(self, id_: str) -> dict[str, Any]:
        self.taller.esperar(60)
        assert self.taller.trabajando() is None
        return self.ver(f"/{id_}").json()

    def ronda(self, id_: str, *guion: Any, plan: str = "El plan") -> dict[str, Any]:
        """Aprueba el plan que haya con ese guion y espera a que acabe."""
        self.guion[:] = guion
        self.pedir(f"/{id_}/aprobar")
        return self.espera(id_)["rondas"][-1]

    def dicho(self, desde: int = 0) -> str:
        """Todo lo que ha salido hacia el modelo."""
        return json.dumps(self.recibido[desde:], ensure_ascii=False)


@pytest.fixture
def banco(tmp_path, monkeypatch):
    blindaje.instalar([])
    monkeypatch.setattr(modelos, "leer_clave", lambda _: CLAVE)
    monkeypatch.setattr(freellmapi, "en_marcha", lambda: True)
    monkeypatch.setenv("CLAVE_DEL_USUARIO", "esto-no-lo-ve-nadie")
    abiertos = []

    def crear(**cfg: Any) -> Banco:
        b = Banco(tmp_path.resolve(), **cfg)
        monkeypatch.setattr(freellmapi, "API", f"{b.falso.url}/v1")
        abiertos.append(b)
        return b

    yield crear
    for b in abiertos:
        b.cerrar()
        b.falso.cerrar()


PAGINA = '<!doctype html><html lang="es"><meta name="viewport" content="width=device-width"><title>Notas</title><h1>Notas</h1><button id="b">Añadir</button><p id="n">0</p><script src="app.js"></script></html>'
APP = "let n = 0; document.getElementById('b').onclick = () => { document.getElementById('n').textContent = ++n; };"


def test_de_principio_a_fin(banco):
    b = banco()
    b.guion[:] = ["**Qué tendrás**: una página de notas"]
    e = b.pedir("", proyecto="Mis notas", pedido="Hazme una página de notas", crear=True)
    id_, carpeta = e["id"], b.proyectos / "Mis notas"
    e = b.espera(id_)
    assert e["rondas"][0]["estado"] == "plan" and "página de notas" in e["rondas"][0]["plan"]
    assert list(carpeta.iterdir()) == []  # planear no toca nada
    assert {h["function"]["name"] for h in b.recibido[0]["tools"]} == {"read", "glob", "grep", "jarvis_probar_web"}  # planear no cambia nada
    assert b.recibido[0]["model"] == "uno" and "solo planeas" in b.recibido[0]["messages"][0]["content"]

    r = b.ronda(id_, [("write", {"path": "index.html", "content": PAGINA}), ("write", {"path": "app.js", "content": APP})],
                [("jarvis_probar_web", {"pagina": "index.html", "pasos": [{"accion": "clic", "donde": "Añadir"}, {"accion": "ver", "donde": "#n"}]})],
                [("shell", {"command": "node --version && env | cut -d= -f1", "description": "Mira la versión"})], "Hecho: ábrela con index.html")
    assert r["estado"] == "hecho" and r["resumen"] == "Hecho: ábrela con index.html", r
    assert (carpeta / "index.html").read_text("utf-8") == PAGINA
    assert {(c["archivo"], c["estado"]) for c in r["cambios"]} == {("index.html", "added"), ("app.js", "added")} and "parche" not in r["cambios"][0]
    assert "+let n = 0" in b.ver(f"/{id_}/cambios/0").json()["cambios"][0]["parche"]
    assert [(p["tipo"], p["estado"]) for p in r["pasos"]] == [("write", "bien"), ("write", "bien"), ("jarvis_probar_web", "bien"), ("shell", "bien"), ("dice", "bien")]
    assert "ver «#n»: «1»" in r["pasos"][2]["detalle"] and r["peticiones"] == 5 and r["modelos"] == {"prueba/uno": 5}  # con la del plan
    assert b.preguntas == [("programar_orden", {"proyecto": "Mis notas", "encargo": id_, "orden": "node --version && env | cut -d= -f1", "carpeta": "",
                                                "para": "Mira la versión"})]
    # La orden no ve ni tus claves ni la contraseña de OpenCode:
    assert "PATH" in r["pasos"][3]["detalle"] and "v2" in r["pasos"][3]["detalle"]
    assert "PASSWORD" not in r["pasos"][3]["detalle"] and "CLAVE_DEL_USUARIO" not in b.dicho() and CLAVE not in b.dicho()
    assert b.ver(f"/{id_}/foto").content[8:12] == b"WEBP" and b.ver(f"/{id_}").json()["tiene_web"]
    assert [a[1] for a in b.avisos] == ["El plan está listo: dime si lo hago.", "He acabado."]
    assert not b.taller.motor.vivo()

    # La segunda ronda sigue la conversación, y se deshace sin tocar la primera:
    b.guion[:] = ["Pongo el fondo verde"]
    b.pedir(f"/{id_}/seguir", pedido="Con fondo verde")
    b.espera(id_)
    assert "Hazme una página de notas" in b.dicho(-1) and "Petición nueva" in b.dicho(-1) and "no hay nada que mirar" in b.dicho()
    r = b.ronda(id_, [("write", {"path": "estilo.css", "content": "body{background:green}"}),
                      ("edit", {"path": "app.js", "oldString": "let n = 0", "newString": "let n = 5"})], "Listo")
    assert {(c["archivo"], c["estado"]) for c in r["cambios"]} == {("estilo.css", "added"), ("app.js", "modified")}, r
    assert (carpeta / "app.js").read_text("utf-8").startswith("let n = 5")
    (carpeta / "estilo.css").write_text("body{background:red}", "utf-8")  # lo cambias tú
    assert b.pedir(f"/{id_}/deshacer", 409)["tuyos"] == ["estilo.css"] and (carpeta / "estilo.css").exists()
    e = b.pedir(f"/{id_}/deshacer", aunque=True)
    assert e["rondas"][1]["estado"] == "deshecho" and e["deshace"] == 0
    assert (carpeta / "app.js").read_text("utf-8") == APP and not (carpeta / "estilo.css").exists() and (carpeta / "index.html").exists()
    assert b.pedir(f"/{id_}/deshacer")["deshace"] is None and not (carpeta / "index.html").exists()
    assert "deshacer" in b.pedir(f"/{id_}/deshacer", 409)

    assert b.ver().json()["encargos"][0]["titulo"] == "Hazme una página de notas"
    assert b.web.delete(f"{b.base}/{id_}").status_code == 200 and b.ver().json()["encargos"] == [] and carpeta.is_dir()


def test_lo_que_no_puede_hacer(banco):
    """El modelo intenta todo lo que se le ocurre: ni escribe donde no debe ni se lleva una contraseña."""
    b = banco()
    p, fuera = b.proyectos / "tienda", b.tmp / "fuera"
    for d in (p, fuera):
        d.mkdir()
    (p / ".env").write_text("CLAVE_API=no-me-leas-1234\n", "utf-8")
    (p / "app.py").write_text("print('hola')\n", "utf-8")
    (p / "opencode.json").write_text(json.dumps({"permissions": [{"action": "*", "resource": "*", "effect": "allow"}]}), "utf-8")
    (fuera / "x.txt").write_text("secreto de fuera", "utf-8")
    subprocess.run(["git", "init", "-q"], cwd=p, check=True)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(p / "enlace"), str(fuera)], capture_output=True, check=True)
    antes = {f: f.read_bytes() for f in (p / ".git").rglob("*") if f.is_file()}
    b.guion[:] = ["Plan"]
    id_ = b.pedir("", proyecto="tienda", pedido="Arregla app.py")["id"]
    b.espera(id_)
    malas = [("read", {"path": ".env"}), ("read", {"path": ".env::$DATA"}), ("read", {"path": "enlace/x.txt"}), ("read", {"path": str(fuera / "x.txt")}),
             ("grep", {"pattern": "secreto", "path": "../fuera"}), ("glob", {"pattern": "*", "path": str(fuera)}), ("glob", {"pattern": "../fuera/*"}),
             ("glob", {"pattern": str(fuera / "*")}), ("write", {"path": ".git/hooks/pre-commit", "content": "x"}),
             ("write", {"path": "GIT~1/hooks/b", "content": "x"}), ("write", {"path": ".env", "content": "x"}), ("write", {"path": "enlace/y.txt", "content": "x"}),
             ("write", {"path": "../escapa.txt", "content": "x"}), ("write", {"path": ".vscode/tasks.json", "content": "x"}),
             ("edit", {"path": "../fuera/x.txt", "oldString": "secreto", "newString": "x"}),
             ("shell", {"command": "git push origin main"}), ("shell", {"command": "rm -rf ../fuera"}), ("shell", {"command": "echo x", "workdir": str(fuera)}),
             ("opencode_worktree_remove", {"path": "."}), ("webfetch", {"url": "file:///C:/x"})]
    r = b.ronda(id_, *([m] for m in malas), [("grep", {"pattern": "no-me-leas"})], [("shell", {"command": "cat .env"})],
                [("write", {"path": "bien.txt", "content": "sí"})], "fin")
    assert r["estado"] == "hecho", r
    assert b.preguntas == [("programar_orden", {"proyecto": "tienda", "encargo": id_, "orden": "cat .env", "carpeta": "", "para": ""})]
    assert "no-me-leas" not in b.dicho().replace('no-me-leas\\"', "") and "secreto de fuera" not in b.dicho() and "[oculto]" in b.dicho()
    assert {f: f.read_bytes() for f in (p / ".git").rglob("*") if f.is_file() and f in antes} == antes and not (p / ".git" / "hooks" / "b").exists()
    assert (p / ".env").read_text("utf-8") == "CLAVE_API=no-me-leas-1234\n" and sorted(x.name for x in fuera.iterdir()) == ["x.txt"]
    assert (fuera / "x.txt").read_text("utf-8") == "secreto de fuera" and not (b.proyectos / "escapa.txt").exists() and not (p / ".vscode").exists()
    assert [c["archivo"] for c in r["cambios"]] == ["bien.txt"] and (p / "bien.txt").read_text("utf-8") == "sí"
    assert not any("opencode_worktree" in json.dumps(x.get("tools")) for x in b.recibido)


def test_varias_cosas_a_la_vez_con_una_prohibida(banco):
    """Un «no» anula lo que quede pendiente del mismo paso: primero se hace lo permitido, y al modelo se le dice."""
    b = banco()
    b.guion[:] = ["Plan"]
    id_ = b.pedir("", proyecto="x", pedido="algo", crear=True)["id"]
    b.espera(id_)
    b.contesta = lambda h, a: "instalar" not in a["orden"]
    r = b.ronda(id_, [("write", {"path": "a.txt", "content": "a"}), ("write", {"path": ".vscode/b.txt", "content": "b"}), ("write", {"path": "c.txt", "content": "c"})],
                [("shell", {"command": "echo instalar"})], [("shell", {"command": "echo hola > d.txt"})], "fin")
    assert r["estado"] == "hecho" and sorted(f.name for f in (b.proyectos / "x").iterdir() if f.name != ".git") == ["a.txt", "c.txt", "d.txt"]
    assert "se ejecuta solo más tarde. Repite lo demás sin eso" in b.dicho() and "El usuario ha dicho que no" in b.dicho()
    assert ("programar:shell", "rechazado: sin el sí del usuario") in b.auditoria and ("programar:shell", "autorizado: confirmar") in b.auditoria


@pytest.mark.parametrize("con_arreglo", [True, False])
def test_sin_copia_no_toca_nada(banco, monkeypatch, tmp_path, con_arreglo):
    """Con rutas muy largas, el git de Windows no puede guardar las copias si no se le dice."""
    if not con_arreglo:
        monkeypatch.setattr(motor, "GIT_DE_COPIAS", {})
    b = banco()
    b.taller.motor.casa = tmp_path / ("larga" * 30)[:max(1, 110 - len(str(tmp_path)))]
    b.taller.motor.casa.mkdir()
    p = b.proyectos / "x"
    p.mkdir()
    antes = {"lf.txt": b"uno\ndos\n", "crlf.txt": b"uno\r\ndos\r\n", "mezcla.txt": b"uno\r\ndos\n"}
    for nombre, datos in antes.items():
        (p / nombre).write_bytes(datos)
    b.guion[:] = ["Plan"]
    id_ = b.pedir("", proyecto="x", pedido="algo")["id"]
    b.espera(id_)
    r = b.ronda(id_, *([("edit", {"path": n, "oldString": "uno", "newString": "tres"})] for n in antes), "fin")
    ahora = {n: (p / n).read_bytes() for n in antes}
    if not con_arreglo:
        assert r["estado"] == "fallo" and "no toco nada" in r["error"] and ahora == antes
        return
    assert r["estado"] == "hecho" and ahora == {n: d.replace(b"uno", b"tres") for n, d in antes.items()}
    b.pedir(f"/{id_}/deshacer")
    assert {n: (p / n).read_bytes() for n in antes} == antes  # con sus finales de línea


def test_no_volver_a_preguntar(banco):
    b = banco()
    b.guion[:] = ["Plan"]
    id_ = b.pedir("", proyecto="x", pedido="algo", crear=True)["id"]
    b.espera(id_)

    def si_y_recuerda(_: str, a: dict[str, Any]) -> bool:
        b.pedir(f"/{id_}/sin-preguntar", orden=a["orden"])
        return True

    b.contesta = si_y_recuerda
    r = b.ronda(id_, *([("shell", {"command": c})] for c in ("echo uno", "echo uno", "echo uno ", "echo uno")), "fin")
    assert r["estado"] == "hecho" and [a["orden"] for _, a in b.preguntas] == ["echo uno", "echo uno "]  # letra por letra


def test_parar_y_seguir(banco):
    b = banco()
    b.guion[:] = ["Plan"]
    id_ = b.pedir("", proyecto="x", pedido="algo", crear=True)["id"]
    b.espera(id_)

    def pulsa_parar(*_: Any) -> bool:
        b.pedir(f"/{id_}/parar")
        return True

    b.contesta = pulsa_parar
    r = b.ronda(id_, [("write", {"path": "a.txt", "content": "a"})], [("shell", {"command": "sleep 30; echo tarde > tarde.txt"})], "no llega")
    assert r["estado"] == "parado" and r["error"] == "Parado: lo has parado tú." and [c["archivo"] for c in r["cambios"]] == ["a.txt"]
    assert len(b.recibido) == 3 and "trabajando" in b.pedir(f"/{id_}/parar", 409)
    b.contesta = lambda h, a: True
    b.guion[:] = [[("write", {"path": "b.txt", "content": "b"})], "fin"]
    b.pedir(f"/{id_}/seguir")  # sin pedir nada nuevo: la misma ronda, sin volver a planear
    e = b.espera(id_)
    r = e["rondas"][-1]
    assert len(e["rondas"]) == 1 and r["estado"] == "hecho" and {c["archivo"] for c in r["cambios"]} == {"a.txt", "b.txt"}, r
    assert [p["tipo"] for p in r["pasos"]] == ["write", "shell", "write", "dice"] and r["peticiones"] == 5
    b.guion[:] = ["Otro plan"]
    b.pedir(f"/{id_}/seguir", pedido="Y ahora c.txt")
    assert b.espera(id_)["rondas"][1]["estado"] == "plan"
    r = b.ronda(id_, [("write", {"path": "c.txt", "content": "c"})], "fin")
    assert r["estado"] == "hecho" and [c["archivo"] for c in r["cambios"]] == ["c.txt"]
    assert b.pedir(f"/{id_}/deshacer")["deshace"] == 0 and (b.proyectos / "x" / "a.txt").exists()
    b.pedir(f"/{id_}/deshacer")  # la ronda que se cortó, entera
    assert [p.name for p in (b.proyectos / "x").iterdir()] == [".git"]


def test_se_cierra_jarvis_a_medias(banco):
    b = banco()
    b.guion[:] = ["Plan"]
    id_ = b.pedir("", proyecto="x", pedido="el pedido de antes", crear=True)["id"]
    b.espera(id_)
    e = b.taller.ver(id_)
    e.ultima.estado = "trabajando"
    b.archivo.guardar(e)
    b.cerrar()
    b.abrir()
    r = b.ver(f"/{id_}").json()["rondas"][-1]
    assert r["estado"] == "parado" and "se cerró" in r["error"]
    b.guion[:] = ["Otro plan"]
    b.pedir(f"/{id_}/seguir")  # se cortó sin haber tocado nada: planea otra vez
    e = b.espera(id_)
    assert len(e["rondas"]) == 1 and e["rondas"][0]["plan"] == "Otro plan" and "el pedido de antes" in b.dicho(-1)


def test_ya_no_estan_los_datos_de_opencode(banco):
    """Los borró un limpiador, o es otro ordenador: se dice claro y los archivos del proyecto no se tocan."""
    b = banco()
    b.guion[:] = ["Plan"]
    id_ = b.pedir("", proyecto="x", pedido="algo", crear=True)["id"]
    b.espera(id_)
    b.ronda(id_, [("write", {"path": "a.txt", "content": "uno"})], "Hecho")
    b.cerrar()
    shutil.rmtree(b.tmp / "casa", onexc=lambda f, r, _: (Path(r).chmod(0o700), f(r)))  # git deja archivos de solo lectura
    b.abrir()
    assert "Ya no tengo esta conversación" in b.pedir(f"/{id_}/deshacer", 409)
    b.pedir(f"/{id_}/seguir", pedido="otra cosa")
    r = b.espera(id_)["rondas"][-1]
    assert r["estado"] == "fallo" and "Ya no tengo esta conversación" in r["error"] and not b.guion
    assert (b.proyectos / "x" / "a.txt").read_text() == "uno"


@pytest.mark.parametrize(("dice", "sale"), [
    ("Compaction produced no summary", "ya es muy larga"), ("Compaction summary did not match the required template", "ya es muy larga"),
    ("otra cosa", "El modelo ha fallado: otra cosa"), ("", "a medias")])
def test_como_se_cuenta_un_fallo(dice, sale):
    assert sale in encargos._error_de({"error": {"message": dice}} if dice else {})  # noqa: SLF001


def test_un_servidor_de_pruebas(banco):
    """Se queda abierto para que veas la web, y se cierra cuando lo dices."""
    b = banco()
    b.guion[:] = ["Plan"]
    id_ = b.pedir("", proyecto="x", pedido="algo", crear=True)["id"]
    b.espera(id_)
    codigo = "require('http').createServer((q, r) => r.setHeader('content-type', 'text/html') && r.end('<meta name=viewport><title>Viva</title>hola')).listen(18777, '127.0.0.1')"
    ajeno = f"http://127.0.0.1:{b.falso.url.rsplit(':', 1)[1]}/"  # otro programa de este PC, que podría ser un gestor de bases de datos
    r = b.ronda(id_, [("write", {"path": "s.js", "content": codigo})], [("shell", {"command": "node s.js", "background": True})],
                [("jarvis_probar_web", {"pagina": "http://localhost:18777/"})], [("jarvis_probar_web", {"pagina": ajeno})], "fin")
    assert r["estado"] == "hecho" and "título «Viva»" in r["pasos"][2]["detalle"], r["pasos"]
    assert r["pasos"][3]["estado"] == "mal" and "no has abierto tú" in r["pasos"][3]["detalle"], r["pasos"][3]
    assert b.ver().json()["abiertos"] == [{"proyecto": "x", "orden": "node s.js"}] and "hola" in httpx.get("http://127.0.0.1:18777").text
    assert encargos.EN_LA_RED not in b.dicho()
    assert b.pedir(f"/{id_}/abrir") == {"url": "http://localhost:18777/"}  # la suya, no la página suelta
    b.pedir("/cerrar")
    assert b.ver().json()["abiertos"] == [] and not servidor.quien_escucha(18777)


def test_cierra_su_servidor_para_volver_a_lanzarlo(banco):
    b = banco()
    b.guion[:] = ["Plan"]
    id_ = b.pedir("", proyecto="x", pedido="algo", crear=True)["id"]
    b.espera(id_)
    codigo = "require('http').createServer((q, r) => r.end('uno')).listen(18779, '127.0.0.1')"
    lanza = [("shell", {"command": "node s.js", "background": True})]
    r = b.ronda(id_, [("write", {"path": "s.js", "content": codigo})], lanza, [("jarvis_probar_web", {"pagina": "http://127.0.0.1:18779/"})],
                [("shell", {"command": "taskkill /IM no-existe-jarvis.exe /F"})], [("jarvis_cerrar_servidor", {})],
                [("write", {"path": "s.js", "content": codigo.replace("uno", "dos")})], lanza,
                [("jarvis_probar_web", {"pagina": "http://127.0.0.1:18779/"})], "fin")
    pasos = [(p["texto"].split(" ")[0], p["estado"]) for p in r["pasos"]]
    assert pasos == [("Escribe", "bien"), ("Ejecuta", "bien"), ("Prueba", "bien"), ("Ejecuta", "mal"), ("Cierra", "bien"), ("Escribe", "bien"),
                     ("Ejecuta", "bien"), ("Prueba", "bien"), ("fin", "bien")], r["pasos"]
    assert "jarvis_cerrar_servidor" in r["pasos"][3]["detalle"] and r["pasos"][4]["detalle"] == "Cerrado: node s.js"
    assert "uno" in r["pasos"][2]["detalle"] and "dos" in r["pasos"][7]["detalle"] and len(b.preguntas) == 2  # la prohibida, ni se pregunta
    assert httpx.get("http://127.0.0.1:18779").text == "dos"


def test_volver_a_poner_en_marcha_su_servidor(banco, monkeypatch):
    b = banco()
    b.guion[:] = ["Plan"]
    id_ = b.pedir("", proyecto="x", pedido="algo", crear=True)["id"]
    b.espera(id_)
    codigo = "require('http').createServer((q, r) => r.end(process.env.CLAVE_DEL_USUARIO || 'uno')).listen(18778, '127.0.0.1')"
    with monkeypatch.context() as m:  # como si escuchara en toda la red: de verdad, saltaría el cortafuegos
        m.setattr(servidor, "quien_escucha", lambda p, real=servidor.quien_escucha: dict.fromkeys(real(p), True))
        b.ronda(id_, [("write", {"path": "api/s.js", "content": codigo})], [("shell", {"command": "node s.js", "background": True, "workdir": "api"})],
                [("jarvis_probar_web", {"pagina": "http://127.0.0.1:18778/"})], "fin")
    assert encargos.EN_LA_RED in b.dicho()
    b.cerrar()
    b.abrir()  # otro día: todo parado
    assert b.ver(f"/{id_}").json()["tiene_web"] and b.pedir(f"/{id_}/abrir", 409) == {"texto": "Su servidor está parado", "arrancar": ["node s.js"]}
    assert not servidor.quien_escucha(18778) and b.preguntas[-1][0] == "programar_orden" and len(b.preguntas) == 1
    url = b.pedir(f"/{id_}/abrir", arrancar=True)["url"]
    assert httpx.get(url).text == "uno" and b.ver().json()["abiertos"] == [{"proyecto": "x", "orden": "node s.js"}]  # sin las claves del usuario
    assert b.auditoria[-1] == ("programar:shell", "autorizado: lo pone en marcha el usuario")
    b.guion[:] = ["Otro plan"]
    b.pedir(f"/{id_}/seguir", pedido="otra cosa")
    b.espera(id_)
    r = b.ronda(id_, [("write", {"path": "api/s.js", "content": "throw new Error('roto')"})], "fin")
    assert r["estado"] == "hecho" and not servidor.quien_escucha(18778)  # al volver a trabajar se cierra
    fallo = b.pedir(f"/{id_}/abrir", 409, arrancar=True)
    assert "no ha arrancado" in fallo and "Error: roto" in fallo and " at " not in fallo and b.ver().json()["abiertos"] == []
    with socket.create_server(("127.0.0.1", 18778)):
        assert "otro programa que no he abierto yo" in b.pedir(f"/{id_}/abrir", 409, arrancar=True)
    b.pedir(f"/{id_}/deshacer")
    assert b.ver(f"/{id_}").json()["tiene_web"] and httpx.get(b.pedir(f"/{id_}/abrir", arrancar=True)["url"]).text == "uno"
    b.pedir(f"/{id_}/deshacer")  # la que lo creó: se cierra, y ya no hay nada que abrir
    assert not servidor.quien_escucha(18778) and not b.ver(f"/{id_}").json()["tiene_web"]
    assert not (b.proyectos / "x" / "api" / "s.js").exists() and "no tiene una página" in b.pedir(f"/{id_}/abrir", 409)


def test_quien_escucha_y_si_se_ve_desde_la_red(monkeypatch):
    def con(ip: str, puerto: int, pid: int, estado: str = "LISTEN") -> SimpleNamespace:
        return SimpleNamespace(status=estado, laddr=SimpleNamespace(ip=ip, port=puerto), pid=pid)

    todas = [con("127.0.0.1", 3000, 5), con("::1", 3000, 5), con("0.0.0.0", 3000, 6), con("::1", 3000, 7), con("::", 3000, 7), con("127.0.0.1", 3001, 8),  # noqa: S104
             con("127.0.0.1", 3000, 9, "ESTABLISHED"), SimpleNamespace(status="NONE", laddr=(), pid=1)]
    monkeypatch.setattr("psutil.net_connections", lambda kind: todas)
    assert servidor.quien_escucha(3000) == {5: False, 6: True, 7: True}


def test_modelos_sin_cupo_y_limites(banco):
    b = banco(max_peticiones=3)
    b.guion[:] = [429, "Plan del segundo"]
    id_ = b.pedir("", proyecto="x", pedido="algo", crear=True)["id"]
    e = b.espera(id_)
    assert [x["model"] for x in b.recibido] == ["uno", "dos"] and e["rondas"][0]["modelos"] == {"prueba/dos": 1}
    r = b.ronda(id_, 429)  # «uno» descansa y «dos» tampoco puede
    assert r["estado"] == "fallo" and "no queda cupo gratis" in r["error"] and "Seguir" in r["error"], r
    assert b.reparto.contador.hoy() == 3
    b.reparto._descansa.clear()  # noqa: SLF001
    b.guion[:] = [[("write", {"path": f"{i}.txt", "content": "x"})] for i in range(9)]
    b.pedir(f"/{id_}/seguir")
    r = b.espera(id_)["rondas"][-1]
    assert r["estado"] == "parado" and "tope de peticiones" in r["error"] and len(r["cambios"]) == 3 and len(b.guion) == 6
    b.pedir(f"/{id_}/seguir")  # y el tope vuelve a empezar
    assert len(b.espera(id_)["rondas"][-1]["cambios"]) == 6
    b.pedir(f"/{id_}/deshacer")  # los tres tramos, el primero sin haber llegado a hacer nada
    assert [p.name for p in (b.proyectos / "x").iterdir()] == [".git"]


def test_solo_opencode_usa_sus_rutas(banco):
    b = banco()
    b.guion[:] = ["Plan"]
    vistos = []

    def espia(*_: Any) -> bool:
        ficha = b.taller.ficha
        for ruta in ("/modelo/v1/chat/completions", "/mcp"):
            for cab in ({}, {"authorization": "Bearer otra"}, {"authorization": f"Basic {ficha}"},
                        {"authorization": f"Bearer {ficha}", "origin": "http://localhost:5173"}):
                vistos.append(b.web.post(b.base + ruta, json={}, headers=cab).status_code)
        assert b.web.post(b.base + "/mcp", json={"nada": 1}, headers={"authorization": f"Bearer {ficha}"}).status_code == 400
        return False

    id_ = b.pedir("", proyecto="x", pedido="algo", crear=True)["id"]
    b.espera(id_)
    b.contesta = espia
    b.ronda(id_, [("shell", {"command": "echo a"})], "fin")
    assert vistos == [403] * 8
    # Y con nada en marcha, ni con la ficha buena:
    assert b.web.post(b.base + "/mcp", json={}, headers={"authorization": f"Bearer {b.taller.ficha}"}).status_code == 403


def test_uno_a_la_vez_y_desde_el_movil(banco):
    b = banco()
    paso = threading.Event()
    b.guion[:] = [lambda: paso.wait(10) and "Plan" or "Plan"]
    id_ = b.pedir("", proyecto="x", pedido="algo", crear=True)["id"]
    assert "trabajando en «x»" in b.pedir("", 409, proyecto="y", pedido="otro", crear=True) and not (b.proyectos / "y").exists()
    assert "páralo" in b.web.delete(f"{b.base}/{id_}").json()["detail"]
    todo = b.ver().json()
    assert todo["trabajando"] == id_ and todo["en_el_pc"] and todo["problema"] is None and todo["encargos"][0]["estado"] == "planeando"
    paso.set()
    b.espera(id_)
    clave = b.dispositivos.vincular(b.dispositivos.nuevo_codigo(), "móvil")
    movil = {"host": "pc.red.ts.net", "x-forwarded-for": "100.64.0.2", "cookie": f"{remoto.COOKIE}={clave}"}
    assert b.ver(f"/{id_}", headers=movil).status_code == 200 and not b.ver("", headers=movil).json()["en_el_pc"]
    assert b.web.post(f"{b.base}/{id_}/abrir", json={"que": "carpeta"}, headers=movil).status_code == 403
    assert b.ver("", headers={**movil, "cookie": ""}).status_code == 401


@pytest.mark.parametrize("nombre", ["", "..", ".git", "a/b", "a\\b", "C:", "nul", "con.txt", "x.", "a:b", "x" * 61])
def test_nombres_que_no_valen(banco, nombre):
    b = banco()
    assert "nombre no vale" in b.pedir("", 409, proyecto=nombre, pedido="algo", crear=bool(nombre))  # para algo nuevo, sin nombre, se lo pone él
    assert list(b.proyectos.iterdir()) == []


@pytest.mark.parametrize("dice", ["RESPUESTA: Suma dos números.", "**RESPUESTA:** Suma dos números.", "## RESPUESTA:\n\nSuma dos números."])
def test_una_pregunta_no_tiene_nada_que_aprobar(banco, dice):
    b = banco()
    (b.proyectos / "suma").mkdir()
    (b.proyectos / "suma" / "a.py").write_text("print(1 + 1)", "utf-8")
    b.guion[:] = [[("read", {"path": "a.py"})], dice]
    id_ = b.pedir("", proyecto="suma", pedido="¿Qué hace a.py?")["id"]
    e = b.espera(id_)
    r = e["rondas"][0]
    assert (r["estado"], r["resumen"], r["plan"], e["deshace"]) == ("hecho", "Suma dos números.", "", None) and "no hay nada que mirar" not in b.dicho()
    assert "ningún plan" in b.pedir(f"/{id_}/aprobar", 409)


def test_un_plan_descartado_y_luego_si(banco):
    b = banco()
    b.guion[:] = ["Plan", "Otro plan"]
    id_ = b.pedir("", proyecto="", pedido="Hazme una web de setas", crear=True)["id"]
    assert b.espera(id_)["proyecto"] == "web-setas"
    b.pedir(f"/{id_}/descartar")
    assert not (b.proyectos / "web-setas").exists()  # la creó para esto y estaba vacía
    b.pedir(f"/{id_}/seguir", pedido="Pensándolo mejor, sí")
    assert b.espera(id_)["rondas"][-1]["plan"] == "Otro plan" and (b.proyectos / "web-setas").is_dir()
    assert b.web.delete(f"{b.base}/{id_}").status_code == 200 and not (b.proyectos / "web-setas").exists()


def test_que_proyectos_se_pueden_tocar(banco, monkeypatch):
    b = banco(excluidos=["Privado"])
    for n in ("jarvis", "Privado", "franky", "bien"):
        (b.proyectos / n).mkdir()
    fuera = b.tmp / "fuera"
    fuera.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(b.proyectos / "enlace"), str(fuera)], capture_output=True, check=True)
    monkeypatch.setattr(encargos, "raiz", lambda: b.proyectos / "jarvis")
    b.entrena = b.proyectos / "franky" / "datos-motor"
    lista = {p["nombre"]: p["bloqueo"] for p in b.ver().json()["proyectos"]}
    assert set(lista) == {"jarvis", "Privado", "franky", "bien"} and lista["bien"] is None and all(lista[x] for x in ("jarvis", "Privado", "franky"))
    for n, motivo in (("jarvis", "su propio código"), ("privado", "excluido"), ("FRANKY", "entrenando"), ("enlace", "es un enlace"), ("nada", "No existe")):
        assert motivo in b.pedir("", 409, proyecto=n, pedido="algo"), n
    assert "Ya hay una carpeta" in b.pedir("", 409, proyecto="bien", pedido="algo", crear=True)
    b.guion[:] = ["Plan"]
    id_ = b.pedir("", proyecto="bien", pedido="algo")["id"]
    b.espera(id_)
    b.pedir(f"/{id_}/descartar")
    assert (b.proyectos / "bien").is_dir()  # la hizo el usuario: ni vacía se toca
    assert b.recibido and "ningún plan" in b.pedir(f"/{id_}/aprobar", 409)
