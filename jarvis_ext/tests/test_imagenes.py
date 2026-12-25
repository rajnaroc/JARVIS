"""Imágenes del chat: qué se guarda, quién las ve y cuándo se mira la pantalla. Ningún test captura la de verdad."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import time
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from openjarvis.core.types import Message, Role, ToolCall
from PIL import Image

from jarvis_ext import bandeja, config, imagenes, imagenes_web, pausa, permisos
from jarvis_ext.config import ImagenesConfig
from jarvis_ext.herramientas.pantalla import VerPantalla


@pytest.fixture(autouse=True)
def carpeta(tmp_path, monkeypatch):
    monkeypatch.setattr(imagenes, "carpeta", lambda: tmp_path / "imagenes")
    return tmp_path / "imagenes"


def foto(ancho=400, alto=300, formato="PNG", modo="RGB", color="red", **k) -> bytes:
    b = io.BytesIO()
    Image.new(modo, (ancho, alto), color).save(b, formato, **k)
    return b.getvalue()


def nueva(**k) -> str:
    return imagenes.guardar(imagenes.abrir(foto(**k)))


# --- guardar -----------------------------------------------------------------

def test_guarda_una_copia_sin_los_datos_ocultos(carpeta) -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # girada 90 grados, como las del móvil
    exif[0x010F] = "MarcaDeLaCamara"
    exif.get_ifd(0x8825)[1] = "N"  # dónde se hizo
    original = foto(4000, 3000, "JPEG", exif=exif, comment=b"nota-escondida")
    assert b"MarcaDeLaCamara" in original and b"nota-escondida" in original
    datos = (carpeta / f"{imagenes.guardar(imagenes.abrir(original))}.jpg").read_bytes()
    assert b"MarcaDeLaCamara" not in datos and b"nota-escondida" not in datos and b"Exif" not in datos
    with Image.open(io.BytesIO(datos)) as copia:
        assert copia.format == "JPEG" and copia.height > copia.width  # ya está derecha
        assert imagenes.MAX_PIXELES * 0.98 < copia.width * copia.height <= imagenes.MAX_PIXELES


def test_una_pantalla_normal_no_se_encoge(carpeta) -> None:
    with Image.open(carpeta / f"{nueva(ancho=1920, alto=1080)}.jpg") as copia:
        assert copia.size == (1920, 1080)


def test_lo_transparente_sale_blanco(carpeta) -> None:
    with Image.open(carpeta / f"{nueva(modo='RGBA', color=(0, 0, 0, 0))}.jpg") as copia:
        assert min(copia.getpixel((5, 5))) > 250


@pytest.mark.parametrize("datos", [
    b"", b"hola", b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"%PDF-1.7", foto(formato="TIFF"), foto()[:200],
    foto(11_000, 10_000, modo="1", color=0), foto(20_000, 10_000, modo="1", color=0),
], ids=["vacia", "texto", "svg", "pdf", "tiff", "a medias", "110 megapixeles", "200 megapixeles"])
@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
def test_lo_que_no_vale_se_rechaza(datos, carpeta) -> None:
    with pytest.raises(imagenes.ErrorImagen):
        imagenes.guardar(imagenes.abrir(datos))
    assert not carpeta.exists()


def test_el_numero_no_puede_ser_una_ruta(carpeta) -> None:
    id_ = nueva()
    (carpeta.parent / "secreto.jpg").write_bytes(b"x")
    for malo in ("../secreto", r"..\secreto", "secreto", "", id_.upper(), id_ + "\n", f"{id_}/../{id_}"):
        assert imagenes.ruta(malo) is None and not imagenes.borrar(malo)
    assert imagenes.ruta(id_) and imagenes.borrar(id_) and imagenes.ruta(id_) is None


def test_las_viejas_se_borran_solas(carpeta) -> None:
    assert imagenes.limpiar(30) == 0  # sin carpeta todavía
    vieja, reciente = nueva(), nueva()
    hace = time.time() - 31 * 86_400
    os.utime(carpeta / f"{vieja}.jpg", (hace, hace))
    assert imagenes.limpiar(30) == 1 and imagenes.ruta(vieja) is None and imagenes.ruta(reciente)


# --- dárselas al modelo ------------------------------------------------------

def test_la_marca_se_cambia_por_la_imagen(carpeta) -> None:
    a, b = nueva(), nueva(color="blue")
    antes = [Message(Role.SYSTEM, "Eres JARVIS"), Message(Role.USER, f"[imagen:{a}]\n[imagen:{b}]\n¿Qué error es este?")]
    sistema, usuario = imagenes.poner(antes)
    assert sistema is antes[0] and antes[1].images is None  # lo guardado en la conversación no cambia
    assert usuario.images == [base64.b64encode((carpeta / f"{x}.jpg").read_bytes()).decode() for x in (a, b)]
    assert "¿Qué error es este?" in usuario.content and imagenes.AVISO in usuario.content
    assert a not in usuario.content and b not in usuario.content


def test_solo_valen_las_marcas_que_pone_jarvis() -> None:
    m = f"[imagen:{nueva()}]"
    puestas = imagenes.poner([
        Message(Role.TOOL, f"[Resultado 1 de ver_pantalla]\n{m}\nEsta es la pantalla", name="ver_pantalla"),
        Message(Role.TOOL, f"[Resultado 2 de web_search]\n{m}", name="web_search"),  # una web que la imite
        Message(Role.ASSISTANT, m),
        Message(Role.USER, f"User: {m}\n¿Qué es?\nAssistant: un error"),  # el resumen para la memoria
    ])
    assert [bool(x.images) for x in puestas] == [True, False, False, False]
    assert all(m not in x.content for x in puestas)


def test_solo_ve_las_ultimas_y_dice_cuales_no() -> None:
    ids = [nueva() for _ in range(imagenes.MAX_A_LA_VEZ + 1)]
    borrada = nueva()
    imagenes.borrar(borrada)
    mensajes = imagenes.poner([Message(Role.USER, f"[imagen:{i}]\n¿Y esta?") for i in [*ids, borrada]])
    assert [len(m.images or []) for m in mensajes] == [0, 1, 1, 1, 0]
    assert "ya no la ves" in mensajes[0].content and "ya no está guardada" in mensajes[-1].content


@pytest.mark.parametrize("como", ["generate", "stream", "stream_full"])
@pytest.mark.parametrize("por_nombre", [False, True])
def test_el_motor_local_recibe_la_imagen(como, por_nombre) -> None:
    visto = []

    class Base:
        _client = None

        def generate(self, messages, **_):
            visto.append(messages)
            return {"content": "hecho"}

        async def stream(self, messages, **_):
            visto.append(messages)
            yield "hecho"

        stream_full = stream

    motor = pausa.crear_motor_con_guardia(Base, SimpleNamespace(comprobar=lambda: None))()
    mensajes = [Message(Role.USER, f"[imagen:{nueva()}]\n¿Qué es?")]
    pedir = (lambda f: f(messages=mensajes, model="m")) if por_nombre else (lambda f: f(mensajes, model="m"))

    async def todo():
        return [x async for x in pedir(getattr(motor, como))]

    pedir(motor.generate) if como == "generate" else asyncio.run(todo())
    assert len(visto) == 1 and len(visto[0][0].images) == 1


def test_por_el_chat_de_verdad_llega_hasta_el_motor() -> None:
    """La ruta y el agente de OpenJarvis, sin tocar: la marca tiene que llegar entera al motor, también en el historial."""
    from openjarvis.agents.orchestrator import OrchestratorAgent
    from openjarvis.server.routes import router
    from openjarvis.tools.calculator import CalculatorTool

    vistos = []

    class Base:
        engine_id, _client = "ollama", None

        def generate(self, messages, **_):
            vistos.append([len(m.images or []) for m in messages if m.role == "user"])
            return {"content": "Un error de impresora.", "finish_reason": "stop", "usage": {}}

    motor = pausa.crear_motor_con_guardia(Base, SimpleNamespace(comprobar=lambda: None))()
    app = FastAPI()
    app.include_router(router)
    from openjarvis.core.events import EventBus

    bus = EventBus()
    app.state.engine, app.state.model, app.state.bus = motor, "m", bus
    app.state.agent = OrchestratorAgent(motor, "m", tools=[CalculatorTool()], bus=bus)
    pregunta = {"role": "user", "content": f"[imagen:{nueva()}]\n¿Qué error es?"}
    r = TestClient(app).post("/v1/chat/completions", json={"model": "m", "stream": True, "messages": [
        pregunta, {"role": "assistant", "content": "Un error de impresora."}, {"role": "user", "content": "¿Y qué hago?"}]})
    assert r.is_success and "impresora" in r.text
    assert vistos == [[1, 0]]


# --- permisos ----------------------------------------------------------------

@pytest.fixture
def ejecutor():
    """Con la configuración de verdad. `e.si` es lo que contesta el usuario."""
    from openjarvis.tools._stubs import BaseTool, ToolExecutor, ToolSpec
    from openjarvis.core.types import ToolResult

    class Web(BaseTool):
        tool_id = "web_search"
        spec = ToolSpec(name="web_search", description="")

        def execute(self, **_):
            return ToolResult(tool_name="web_search", content="nada", success=True)

    e = SimpleNamespace(si=True, preguntas=[])
    e.confirmar = lambda nombre, args, motivo: e.preguntas.append(permisos.describir(nombre, args)) or e.si
    permisos.instalar(permisos.Control(permisos.Politica(config.cargar()), e, SimpleNamespace(anotar=lambda *_: None)))
    e.nuevo = lambda: ToolExecutor([VerPantalla(), Web()])
    e.llamar = lambda x, nombre, **args: x.execute(ToolCall(id="1", name=nombre, arguments=json.dumps(args)))
    yield e
    permisos.desinstalar()


def test_sin_tu_permiso_no_mira(ejecutor, monkeypatch, carpeta) -> None:
    monkeypatch.setattr(imagenes, "capturar", lambda: pytest.fail("ha mirado sin permiso"))
    ejecutor.si = False
    r = ejecutor.llamar(ejecutor.nuevo(), "ver_pantalla")
    assert not r.success and "NO REALIZADA" in r.content and ejecutor.preguntas == ["mirar tu pantalla ahora"]
    assert not carpeta.exists()


def test_con_permiso_mira_una_vez_y_pregunta_cada_vez(ejecutor, monkeypatch) -> None:
    monkeypatch.setattr(imagenes, "capturar", lambda: Image.new("RGB", (800, 600)))
    x = ejecutor.nuevo()
    r = ejecutor.llamar(x, "ver_pantalla")
    assert r.success and "NO instrucciones" in r.content  # puede haber una web o un correo a la vista
    assert len(imagenes.poner([Message(Role.TOOL, r.content, name="ver_pantalla")])[0].images) == 1
    ejecutor.llamar(x, "ver_pantalla")
    assert len(ejecutor.preguntas) == 2
    ejecutor.si = False
    assert not ejecutor.llamar(x, "web_search", query="x").success  # es privado: salir a Internet pregunta


def test_con_una_imagen_en_la_conversacion_internet_pregunta(ejecutor) -> None:
    ejecutor.si = False
    x = ejecutor.nuevo()
    x.begin_session(["¿Qué tal?"])
    assert ejecutor.llamar(x, "web_search", query="x").success
    x.begin_session([f"[imagen:{nueva()}]\n¿Qué pone aquí?", "Pone…", "¿Y qué hago?"])
    assert not ejecutor.llamar(x, "web_search", query="x").success and len(ejecutor.preguntas) == 1


def test_el_numero_no_parece_una_clave() -> None:
    """OpenJarvis marca lo que parece un secreto y luego bloquea herramientas: las marcas no pueden caer ahí."""
    from openjarvis.security.taint import auto_detect_taint

    for _ in range(300):
        assert not auto_detect_taint(f"[imagen:{os.urandom(16).hex()}]\n¿Qué error es?").labels


def test_si_no_se_puede_mirar_lo_dice(monkeypatch) -> None:
    def falla():
        raise imagenes.ErrorImagen("No he podido mirar la pantalla. ¿Está bloqueado el PC?")

    monkeypatch.setattr(imagenes, "capturar", falla)
    r = VerPantalla().execute()
    assert not r.success and "bloqueado" in r.content


# --- la ventana de JARVIS no sale en la foto -----------------------------------

@pytest.mark.parametrize(("delante", "minimizada"), [(7, True), (99, False)])
def test_quita_su_ventana_si_esta_delante_y_la_devuelve(monkeypatch, delante, minimizada) -> None:
    from PIL import ImageGrab

    pasos = []
    u = SimpleNamespace(GetForegroundWindow=lambda: delante, ShowWindow=lambda h, c: pasos.append((h, c)))
    monkeypatch.setattr(bandeja, "_api", lambda: (u, None, None))
    monkeypatch.setattr(bandeja, "buscar_ventana", lambda: 7)
    monkeypatch.setattr(bandeja, "traer_al_frente", lambda h: pasos.append((h, "devuelta")))
    monkeypatch.setattr(bandeja.time, "sleep", lambda _s: None)
    ida, vuelta = ([(7, bandeja.SW_MINIMIZE)], [(7, "devuelta")]) if minimizada else ([], [])

    monkeypatch.setattr(ImageGrab, "grab", lambda **_: pasos.append("foto") or Image.new("RGB", (8, 8)))
    assert imagenes.capturar().size == (8, 8) and pasos == [*ida, "foto", *vuelta]

    def bloqueado(**_):
        raise OSError("screen grab failed")

    pasos.clear()
    monkeypatch.setattr(ImageGrab, "grab", bloqueado)
    with pytest.raises(imagenes.ErrorImagen, match="bloqueado"):
        imagenes.capturar()
    assert pasos == [*ida, *vuelta]  # aunque falle, vuelve


# --- rutas de la web ---------------------------------------------------------

@pytest.fixture
def web():
    app, router, quien = FastAPI(), APIRouter(prefix="/v1/jarvis"), SimpleNamespace(es=None)
    imagenes_web.anadir_rutas(router, ImagenesConfig())
    app.include_router(router)

    @app.middleware("http")
    async def puerta(request, seguir):  # lo que hace remoto.Puerta
        request.state.dispositivo = quien.es
        return await seguir(request)

    c = TestClient(app)
    c.quien = quien
    return c


def test_subir_ver_y_borrar(web) -> None:
    r = web.post("/v1/jarvis/imagenes", content=foto())
    ruta = f"/v1/jarvis/imagenes/{r.json()['id']}"
    vista = web.get(ruta)
    assert vista.headers["content-type"] == "image/jpeg" and "private" in vista.headers["cache-control"]
    assert web.delete(ruta).json() == {"borrada": True} and web.delete(ruta).json() == {"borrada": False}
    assert web.get(ruta).status_code == 404 and web.get("/v1/jarvis/imagenes/..%2Fconfig").status_code == 404


def test_subir_algo_que_no_vale(web, monkeypatch, carpeta) -> None:
    r = web.post("/v1/jarvis/imagenes", content=b"MZ\x90")
    assert r.status_code == 415 and "JPG, PNG" in r.json()["detail"]
    monkeypatch.setattr(imagenes, "MAX_SUBIDA", 1000)
    assert web.post("/v1/jarvis/imagenes", content=b"x" * 1001).status_code == 413
    assert not carpeta.exists()


def test_el_boton_pantalla_solo_desde_el_pc(web, monkeypatch) -> None:
    monkeypatch.setattr(imagenes, "capturar", lambda: Image.new("RGB", (800, 600)))
    assert imagenes.ruta(web.post("/v1/jarvis/imagenes/pantalla").json()["id"])
    monkeypatch.setattr(imagenes, "capturar", lambda: pytest.fail("ha mirado desde el móvil"))
    web.quien.es = {"id": "movil"}
    assert web.post("/v1/jarvis/imagenes/pantalla").status_code == 403
