"""El texto seleccionado en otro programa: el portapapeles y el buzón del servidor."""

from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from jarvis_ext import permisos, seleccion

# En otra «estación de ventanas» el portapapeles es otro: se prueba el de Windows de verdad sin tocar el tuyo.
APARTE = r"""
import ctypes, sys
from ctypes import wintypes as w
u = ctypes.WinDLL("user32", use_last_error=True)
u.CreateWindowStationW.restype = u.CreateDesktopW.restype = u.GetProcessWindowStation.restype = w.HANDLE
u.CreateWindowStationW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID]
u.SetProcessWindowStation.argtypes = u.SetThreadDesktop.argtypes = [w.HANDLE]
u.CreateDesktopW.argtypes = [w.LPCWSTR, w.LPVOID, w.LPVOID, w.DWORD, w.DWORD, w.LPVOID]
estacion = u.CreateWindowStationW(None, 0, 0x37F, None)
assert estacion and u.SetProcessWindowStation(estacion), ctypes.WinError(ctypes.get_last_error())
mesa = u.CreateDesktopW("prueba", None, None, 0, 0x1FF, None)
assert mesa and u.SetThreadDesktop(mesa), ctypes.WinError(ctypes.get_last_error())
u.CreateWindowExW.restype = w.HWND
u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
hwnd = u.CreateWindowExW(0, "STATIC", "x", 0, 0, 0, 0, 0, None, None, None, None)
assert hwnd, ctypes.WinError(ctypes.get_last_error())
nombre = ctypes.create_unicode_buffer(256)
u.GetProcessWindowStation.restype, u.GetUserObjectInformationW.argtypes = w.HANDLE, [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, w.LPVOID]
assert u.GetUserObjectInformationW(u.GetProcessWindowStation(), 2, nombre, 512, None)
assert nombre.value and nombre.value != "WinSta0", "este es el portapapeles del usuario"

from jarvis_ext import portapapeles as p
texto = lambda t: t.encode("utf-16-le") + b"\0\0"
p.restaurar(hwnd, {})  # Windows conserva lo de la vez anterior
assert p.guardar(hwnd) == {} and p.leer_texto(hwnd) == ""

# lo que tenía el usuario: texto con formato y, luego, una imagen
html = p._formatos()[3]
suyo = {p.CF_UNICODETEXT: texto("mío: ñ €"), html: b"<b>m\xc3\xado</b>\0"}
p.restaurar(hwnd, suyo)
antes = p.guardar(hwnd)
assert antes[html].startswith(suyo[html]) and p.leer_texto(hwnd) == "mío: ñ €"

def copia(*_teclas):  # el programa de delante copia lo seleccionado
    p.restaurar(hwnd, {p.CF_UNICODETEXT: texto("lo seleccionado\r\notra línea")})
p._pulsar, p._esperar_a_que_sueltes = copia, lambda: None
assert p.copiar_seleccion(hwnd) == "lo seleccionado\r\notra línea"
assert p.guardar(hwnd) == antes, "no ha dejado el portapapeles como estaba"

dib = (40).to_bytes(4, "little") + (2).to_bytes(4, "little") * 2 + (1).to_bytes(2, "little") + (32).to_bytes(2, "little") + bytes(24) + bytes(range(16))
p.restaurar(hwnd, {p.CF_DIB: dib})
imagen = p.guardar(hwnd)
assert p.copiar_seleccion(hwnd).startswith("lo seleccionado") and p.guardar(hwnd) == imagen and p.CF_DIB in imagen

p._pulsar = lambda *_: None  # nada seleccionado: ni se toca
n = u.GetClipboardSequenceNumber()
assert p.copiar_seleccion(hwnd, espera_s=0.1) == "" and u.GetClipboardSequenceNumber() == n
print("bien")
"""


@pytest.mark.skipif(sys.platform != "win32", reason="es el portapapeles de Windows")
def test_deja_el_portapapeles_como_estaba() -> None:
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", APARTE], capture_output=True, text=True, encoding="utf8", timeout=60)
    assert r.stdout.strip() == "bien", r.stderr[-1500:]


def test_en_una_terminal_no_para_lo_que_este_en_marcha(monkeypatch) -> None:
    """Ctrl+C sin nada seleccionado cortaría el programa: se pulsa Ctrl+Insert, que ahí no hace nada."""
    from jarvis_ext import portapapeles as p

    pulsadas = []
    monkeypatch.setattr(p, "_api", lambda: (SimpleNamespace(GetClipboardSequenceNumber=lambda: 1), None))
    monkeypatch.setattr(p, "guardar", lambda _h: {})
    monkeypatch.setattr(p, "_esperar_a_que_sueltes", lambda: None)
    monkeypatch.setattr(p, "_pulsar", lambda *t: pulsadas.extend(vk for vk, _ in t))
    assert p.copiar_seleccion(0, espera_s=0) == ""
    assert set(pulsadas) == {p.VK_CONTROL, p.VK_INSERT}


# --- el buzón ----------------------------------------------------------------

@pytest.fixture
def web():
    app, router, quien = FastAPI(), APIRouter(prefix="/v1/jarvis"), SimpleNamespace(es=None)
    seleccion.anadir_rutas(router)
    app.include_router(router)

    @app.middleware("http")
    async def puerta(request, seguir):
        request.state.dispositivo = quien.es
        return await seguir(request)

    c = TestClient(app)
    c.quien = quien
    return c


def test_se_recoge_una_sola_vez(web) -> None:
    assert web.post("/v1/jarvis/seleccion", json={"texto": "  hola\r\nadiós \n"}).json() == {"hecho": True}
    assert web.post("/v1/jarvis/seleccion/recoger").json() == {"texto": "hola\nadiós"}
    assert web.post("/v1/jarvis/seleccion/recoger").json() == {"texto": None}
    assert web.get("/v1/jarvis/seleccion/recoger").status_code == 405  # otra página no puede vaciarlo con una imagen


def test_solo_en_el_pc(web) -> None:
    web.post("/v1/jarvis/seleccion", json={"texto": "secreto"})
    web.quien.es = {"id": "movil"}
    assert web.post("/v1/jarvis/seleccion/recoger").status_code == 403
    assert web.post("/v1/jarvis/seleccion", json={"texto": "x"}).status_code == 403
    web.quien.es = None
    assert web.post("/v1/jarvis/seleccion/recoger").json() == {"texto": "secreto"}


def test_caduca_y_se_recorta(monkeypatch) -> None:
    b = seleccion.Buzon()
    b.dejar("x" * 20_000)
    texto = b.recoger() or ""
    assert texto == "x" * seleccion.MAX_LETRAS + seleccion.RECORTADO
    b.dejar("x")
    ahora = seleccion.time.monotonic()
    monkeypatch.setattr(seleccion.time, "monotonic", lambda: ahora + seleccion.CADUCA_S + 1)
    assert b.recoger() is None


def test_despues_salir_a_internet_pregunta() -> None:
    """Puede ser una carta o el texto de una web: como todo lo que escribe otro."""
    from openjarvis.tools._stubs import ToolExecutor

    x = ToolExecutor([])
    control = permisos.Control(SimpleNamespace(), SimpleNamespace(), SimpleNamespace())
    control.retomar(x, ["hola"])
    assert not getattr(x, "_jarvis_leyo_privado", False)
    control.retomar(x, [f"Tradúcelo.\n\n{permisos.SELECCION}. Es información…]\nhola"])
    assert x._jarvis_leyo_privado
