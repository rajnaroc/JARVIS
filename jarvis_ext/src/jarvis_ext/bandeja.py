"""JARVIS junto al reloj: `jarvisx bandeja`.

Pone el icono de JARVIS en la bandeja de Windows y registra un atajo de teclado global (Ctrl+Alt+J si no se dice otro
en `[bandeja] atajo` de jarvis.toml). Pulsar el atajo o hacer clic en el icono trae al frente la ventana de JARVIS o,
si está cerrada, la abre con `jarvisx app`, que arranca el servidor si hace falta. Con clic derecho sale un menú con
el estado, «Escuchar «Jarvis»» (el micrófono, apagado de fábrica: fondo.py), «Quitar el icono» y «Cerrar JARVIS del todo».

Un segundo atajo (Ctrl+Alt+K) coge el texto seleccionado en el programa que tengas delante y abre JARVIS con él, sin mandar
nada a ningún modelo hasta que elijas qué hacer. Una sola copia: si ya hay una, la nueva le pide que abra la ventana y se
cierra. Hecho con las funciones de Windows (ctypes), sin instalar nada.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import logging
import subprocess
import sys
import threading
import time
import urllib.request
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

from jarvis_ext import portapapeles

log = logging.getLogger(__name__)

CLASE = "JarvisBandeja"
MUTEX = "Local\\JARVIS-bandeja"
TITULO = "JARVIS"
VENTANA_S = 10.0  # lo que puede tardar en verse la ventana con el servidor ya en marcha

# ── Atajo ────────────────────────────────────────────────────────────────────

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
_MODIFICADORES = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "mayús": MOD_SHIFT,
                  "mayus": MOD_SHIFT, "shift": MOD_SHIFT, "win": MOD_WIN}


class AtajoNoValido(ValueError):
    pass


def leer_atajo(texto: str) -> tuple[int, int] | None:
    """«Ctrl+Alt+J» → (modificadores, tecla virtual). None si está vacío: sin atajo."""
    partes = [p.strip() for p in texto.split("+") if p.strip()]
    if not partes:
        return None
    *mods, tecla = partes
    valor = 0
    for m in mods:
        if m.lower() not in _MODIFICADORES:
            raise AtajoNoValido(f"«{m}» no es Ctrl, Alt, Mayús ni Win")
        valor |= _MODIFICADORES[m.lower()]
    if not valor & (MOD_CONTROL | MOD_ALT):
        raise AtajoNoValido("el atajo necesita Ctrl o Alt, para no quitarle una tecla normal a los demás programas")
    t = tecla.upper()
    if len(t) == 1 and (t.isascii() and t.isalnum()):
        vk = ord(t)
    elif t.startswith("F") and t[1:].isdigit() and 1 <= int(t[1:]) <= 12:
        vk = 0x70 + int(t[1:]) - 1
    else:
        raise AtajoNoValido(f"«{tecla}» no es una letra, un número ni F1–F12")
    return valor | MOD_NOREPEAT, vk


# ── Qué hacer al pulsar ──────────────────────────────────────────────────────


def es_la_ventana(titulo: str, clase: str) -> bool:
    """La ventana de `jarvisx app`: Edge en modo aplicación, con el título de la web («JARVIS» o «(1) … · JARVIS»)."""
    return clase == "Chrome_WidgetWin_1" and (titulo == TITULO or titulo.endswith(f"· {TITULO}"))


@dataclass
class Lanzador:
    """Abre la ventana con `jarvisx app` y recuerda que lo ha hecho, para no abrir dos mientras arranca."""

    orden: list[str] = field(default_factory=lambda: [str(Path(sys.executable).with_name("pythonw.exe")), "-m",
                                                      "jarvis_ext.cli", "app"])
    proceso: subprocess.Popen[bytes] | None = None
    desde: float = 0.0

    def arrancando(self) -> bool:
        """`jarvisx app` puede seguir ahí con la ventana cerrada, cuidando del servidor: eso ya no es arrancar."""
        from jarvis_ext import app

        if self.proceso is None or self.proceso.poll() is not None:
            return False
        return time.monotonic() - self.desde < VENTANA_S or app.estado_servidor() != "jarvis"

    def lanzar(self) -> None:
        from jarvis_ext import config

        self.desde = time.monotonic()
        self.proceso = subprocess.Popen(self.orden, cwd=config.raiz(), stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def mostrar(buscar: Callable[[], int | None], traer: Callable[[int], None], lanzador: Lanzador) -> str:
    """Trae la ventana al frente o la abre. Devuelve lo que ha hecho, para el registro y los tests."""
    if (ventana := buscar()) is not None:
        traer(ventana)
        return "al frente"
    if lanzador.arrancando():
        return "ya se está abriendo"  # el servidor tarda: no abrir otra
    lanzador.lanzar()
    return "abierta"


class Escucha:
    """«Jarvis» con la ventana cerrada: un proceso aparte con el micrófono (fondo.py), que se cierra al cerrarse su entrada.

    `al_cambiar(estado, texto)` llega desde otro hilo. Estado «»: apagada.
    """

    def __init__(self, al_cambiar: Callable[[str, str], None], orden: list[str] | None = None) -> None:
        self._al_cambiar = al_cambiar
        self._orden = orden or [str(Path(sys.executable).with_name("python.exe")), "-m", "jarvis_ext.cli", "voz", "--fondo"]
        self._proceso: subprocess.Popen[str] | None = None
        self.estado = self.texto = ""

    @property
    def encendida(self) -> bool:
        return self._proceso is not None

    def encender(self) -> None:
        from jarvis_ext import app, config

        if self.encendida:
            return
        with open(app.carpeta() / "escucha.log", "wb") as registro:  # fallos; nunca lo que se oye
            p = subprocess.Popen(self._orden, cwd=config.raiz(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=registro,
                                 encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._proceso = p
        self._poner("preparando", "")
        threading.Thread(target=self._leer, args=(p,), name="jarvis-escucha", daemon=True).start()

    def apagar(self) -> None:
        p, self._proceso = self._proceso, None
        if p is not None and p.stdin is not None:
            with contextlib.suppress(OSError):
                p.stdin.close()
            self._poner("", "")

    def _poner(self, estado: str, texto: str) -> None:
        self.estado, self.texto = estado, texto
        self._al_cambiar(estado, texto)

    def _leer(self, p: subprocess.Popen[str]) -> None:
        for linea in p.stdout or ():
            with contextlib.suppress(ValueError, KeyError, TypeError):
                d = json.loads(linea)
                if p is self._proceso:
                    self._poner(str(d["estado"]), str(d["texto"]))
        if p is self._proceso:  # se ha cerrado sin que nadie se lo pida
            self._proceso = None
            texto = self.texto if self.estado == "error" else "He dejado de escuchar. Mira escucha.log."
            self.estado = ""
            self._al_cambiar("error", texto)


def resumen(url: str = "http://localhost:8000", espera_s: float = 1.5) -> str:
    """Una línea para el menú: si el servidor está en marcha, si está en pausa y cuántos avisos esperan su hora."""
    from jarvis_ext import app

    try:
        with urllib.request.urlopen(f"{url}/v1/jarvis/estado", timeout=espera_s) as r:
            pausa = json.load(r).get("pausa") or {}
    except (OSError, ValueError):
        return "Servidor parado"
    n = app.pendientes(url, espera_s) or 0
    avisos = f" · {n} avisos pendientes" if n > 1 else " · 1 aviso pendiente" if n else ""
    if pausa.get("activa"):
        return f"En pausa: {pausa.get('motivo') or 'sin motivo'}"[:100] + avisos
    return "Servidor en marcha" + avisos


def mandar_texto(texto: str, url: str = "http://localhost:8000", espera_s: float = 2.0) -> bool:
    """Deja el texto seleccionado en el servidor para que lo recoja la ventana. False si JARVIS no está en marcha."""
    from jarvis_ext import app

    if app.estado_servidor(url) != "jarvis":  # en ese puerto puede haber otro programa: a ese no se le manda
        return False
    peticion = urllib.request.Request(f"{url}/v1/jarvis/seleccion", json.dumps({"texto": texto}).encode(),
                                      {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(peticion, timeout=espera_s) as r:
            return r.status == 200
    except OSError:
        return False


def insistir(texto: str, espera_s: float = 120.0, mandar: Callable[[str], bool] = mandar_texto) -> bool:
    """Lo mismo, esperando a que el servidor arranque con la ventana."""
    limite = time.monotonic() + espera_s
    while not (hecho := mandar(texto)) and time.monotonic() < limite:
        time.sleep(0.5)
    return hecho


# ── Windows ──────────────────────────────────────────────────────────────────

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

WM_DESTROY, WM_CLOSE, WM_HOTKEY, WM_NULL = 0x0002, 0x0010, 0x0312, 0x0000
WM_LBUTTONUP, WM_RBUTTONUP, WM_APP = 0x0202, 0x0205, 0x8000
WM_ICONO, WM_ABRIR = WM_APP + 1, WM_APP + 2
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
NIIF_INFO, NIIF_WARNING = 0x1, 0x2
IMAGE_ICON, LR_LOADFROMFILE, LR_DEFAULTSIZE = 1, 0x10, 0x40
MF_STRING, MF_GRAYED, MF_CHECKED, MF_SEPARATOR = 0x0, 0x1, 0x8, 0x800
TPM_RIGHTBUTTON, TPM_RETURNCMD = 0x2, 0x100
SW_MINIMIZE, SW_RESTORE = 6, 9
ERROR_ALREADY_EXISTS = 183
ASFW_ANY = wintypes.DWORD(-1 & 0xFFFFFFFF)
ID_ATAJO, ID_TEXTO, ID_ABRIR, ID_QUITAR, ID_ESCUCHAR, ID_CERRAR = 1, 2, 10, 11, 12, 13


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR)]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD), ("guidItem", GUID), ("hBalloonIcon", wintypes.HICON)]


def _api() -> tuple[ctypes.WinDLL, ctypes.WinDLL, ctypes.WinDLL]:
    u = ctypes.WinDLL("user32", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    s = ctypes.WinDLL("shell32", use_last_error=True)
    u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.DefWindowProcW.restype = LRESULT
    u.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    u.RegisterClassW.restype = wintypes.ATOM
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                  wintypes.HINSTANCE, wintypes.LPVOID]
    u.CreateWindowExW.restype = wintypes.HWND
    u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    u.FindWindowW.restype = wintypes.HWND
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    u.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    u.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                             wintypes.UINT]
    u.LoadImageW.restype = wintypes.HANDLE
    u.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    u.CreatePopupMenu.restype = wintypes.HMENU
    u.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                 wintypes.HWND, wintypes.LPVOID]
    u.DestroyMenu.argtypes = [wintypes.HMENU]
    u.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    u.IsIconic.argtypes = [wintypes.HWND]
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    u.GetForegroundWindow.restype = wintypes.HWND
    u.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    u.DestroyWindow.argtypes = [wintypes.HWND]
    u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    u.PostQuitMessage.argtypes = [ctypes.c_int]
    u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    u.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    u.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    u.DispatchMessageW.restype = LRESULT
    u.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    u.RegisterWindowMessageW.restype = wintypes.UINT
    k.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    k.CreateMutexW.restype = wintypes.HANDLE
    k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    k.GetModuleHandleW.restype = wintypes.HMODULE
    s.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    return u, k, s


def buscar_ventana() -> int | None:
    """La ventana de JARVIS abierta, si la hay."""
    u, _, _ = _api()
    encontrada: list[int] = []

    @WNDENUMPROC
    def mirar(hwnd: int, _: int) -> bool:
        if not u.IsWindowVisible(hwnd):
            return True
        titulo, clase = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(64)
        u.GetWindowTextW(hwnd, titulo, 256)
        u.GetClassNameW(hwnd, clase, 64)
        if es_la_ventana(titulo.value, clase.value):
            encontrada.append(hwnd)
            return False
        return True

    u.EnumWindows(mirar, 0)
    return encontrada[0] if encontrada else None


def traer_al_frente(hwnd: int) -> None:
    u, _, _ = _api()
    if u.IsIconic(hwnd):
        u.ShowWindow(hwnd, SW_RESTORE)
    u.SetForegroundWindow(hwnd)


@contextlib.contextmanager
def sin_la_ventana(espera_s: float = 0.4) -> Iterator[None]:
    """Quita de delante la ventana de JARVIS mientras dura, para ver lo que tapa. Si no está delante, no la toca."""
    u, _, _ = _api()
    hwnd = buscar_ventana()
    if hwnd is None or u.GetForegroundWindow() != hwnd:
        yield
        return
    u.ShowWindow(hwnd, SW_MINIMIZE)
    try:
        time.sleep(espera_s)  # lo que tarda Windows en quitarla
        yield
    finally:
        traer_al_frente(hwnd)


def avisar_a_la_otra() -> bool:
    """Si ya hay un icono de JARVIS, le pide que abra la ventana. True si lo había."""
    u, _, _ = _api()
    hwnd = u.FindWindowW(CLASE, None)
    if not hwnd:
        return False
    # Quien acaba de abrirse puede poner ventanas delante; la otra copia no, si no se lo cede.
    u.AllowSetForegroundWindow(ASFW_ANY)
    u.PostMessageW(hwnd, WM_ABRIR, 0, 0)
    return True


class Bandeja:
    def __init__(self, atajo: str, icono: Path, lanzador: Lanzador | None = None, atajo_texto: str = "") -> None:
        self.u, self.k, self.s = _api()
        # {número: (como se escribe, (modificadores, tecla))}; los que no se pueden registrar se quitan
        self.atajos = {i: (t, a) for i, t in ((ID_ATAJO, atajo), (ID_TEXTO, atajo_texto)) if (a := leer_atajo(t))}
        self.icono_ruta = icono
        self.lanzador = lanzador or Lanzador()
        self.escucha = Escucha(self._voz)
        self._estrenada = False  # ya ha dicho que escucha
        self.hwnd: int = 0
        self._proc = WNDPROC(self._mensaje)  # que no lo borre el recolector mientras viva la ventana
        self._barra = self.u.RegisterWindowMessageW("TaskbarCreated")

    # La ventana oculta que recibe el atajo y los clics del icono.
    def crear(self) -> None:
        instancia = self.k.GetModuleHandleW(None)
        clase = WNDCLASSW(lpfnWndProc=self._proc, hInstance=instancia, lpszClassName=CLASE)
        if not self.u.RegisterClassW(ctypes.byref(clase)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.hwnd = self.u.CreateWindowExW(0, CLASE, TITULO, 0, 0, 0, 0, 0, None, None, instancia, None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self.hicono = self.u.LoadImageW(None, str(self.icono_ruta), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
        self._icono(NIM_ADD)
        for numero, (texto, teclas) in list(self.atajos.items()):
            if not self.u.RegisterHotKey(self.hwnd, numero, *teclas):
                log.warning("bandeja: no se ha podido registrar %s", texto)
                self.aviso(f"{texto} ya lo usa otro programa. Cámbialo en la sección [bandeja] de jarvis.toml.")
                del self.atajos[numero]

    def _datos(self) -> NOTIFYICONDATAW:
        return NOTIFYICONDATAW(cbSize=ctypes.sizeof(NOTIFYICONDATAW), hWnd=self.hwnd, uID=1)

    def _icono(self, que: int) -> None:
        d = self._datos()
        d.uFlags, d.uCallbackMessage, d.hIcon = NIF_MESSAGE | NIF_ICON | NIF_TIP, WM_ICONO, self.hicono
        como = {"preparando": " · preparando el micrófono", "escuchando": " · escuchando «Jarvis»",
                "pausa": f" · micrófono en pausa: {self.escucha.texto}"}.get(self.escucha.estado, "")
        d.szTip = ((f"JARVIS ({self.atajos[ID_ATAJO][0]})" if ID_ATAJO in self.atajos else "JARVIS") + como)[:127]
        self.s.Shell_NotifyIconW(que, ctypes.byref(d))

    def aviso(self, texto: str, que: int = NIIF_WARNING) -> None:
        d = self._datos()
        d.uFlags, d.szInfoTitle, d.szInfo, d.dwInfoFlags = NIF_INFO, "JARVIS", texto[:255], que
        self.s.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(d))

    def _voz(self, estado: str, texto: str) -> None:
        """Cómo va el micrófono. Llega desde otro hilo: lo de abrir la ventana se le pide al nuestro."""
        if estado == "permiso":
            self.u.PostMessageW(self.hwnd, WM_ABRIR, 0, 0)  # por voz no se aprueba nada: que lo veas
            self.escucha.estado = "escuchando"
        if estado == "error":
            log.warning("bandeja: %s", texto)
            self.aviso(texto)
        if estado == "escuchando" and not self._estrenada:
            self._estrenada = True
            nube = " Contesta un modelo en la nube: le llega lo que digas como texto, no tu voz." if texto else ""
            self.aviso(f"Te escucho: di «Jarvis» y lo que quieras. Para apagar el micrófono, clic derecho en mi icono.{nube}", NIIF_INFO)
        self._icono(NIM_MODIFY)

    def alternar_escucha(self) -> None:
        self._estrenada = False
        try:
            self.escucha.apagar() if self.escucha.encendida else self.escucha.encender()
        except OSError as exc:
            self.aviso(f"No se ha podido encender el micrófono: {exc}")

    def cerrar_todo(self) -> None:
        """La ventana, el micrófono, el servidor y este icono."""
        self.escucha.apagar()
        if (ventana := buscar_ventana()) is not None:
            self.u.PostMessageW(ventana, WM_CLOSE, 0, 0)

        def parar() -> None:
            from jarvis_ext import inicio

            try:
                log.info("bandeja: %s", inicio.parar())
            except Exception as exc:  # noqa: BLE001 - si no se puede parar, el icono se queda y lo dice
                log.warning("bandeja: no se ha podido parar el servidor (%s)", exc)
                self.aviso(f"No se ha podido parar el servidor: {exc}")
                return
            self.u.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

        threading.Thread(target=parar, name="jarvis-cerrar", daemon=True).start()

    def abrir(self) -> None:
        try:
            log.info("bandeja: ventana %s", mostrar(buscar_ventana, traer_al_frente, self.lanzador))
        except OSError as exc:
            log.warning("bandeja: no se ha podido abrir JARVIS (%s)", exc)
            self.aviso(f"No se ha podido abrir JARVIS: {exc}")

    def texto_seleccionado(self) -> None:
        """Abre JARVIS con el texto seleccionado en el programa de delante. Qué hacer con él se elige en la ventana."""
        try:
            texto = portapapeles.copiar_seleccion(self.hwnd)
        except OSError as exc:
            log.warning("bandeja: no se ha podido usar el portapapeles (%s)", exc)
            texto = ""
        if not texto.strip():
            self.aviso("No veo ningún texto seleccionado, o ese programa no deja copiarlo.")
            return
        if not mandar_texto(texto):
            threading.Thread(target=insistir, args=(texto,), name="jarvis-texto", daemon=True).start()
        self.abrir()

    def menu(self) -> None:
        m = self.u.CreatePopupMenu()

        def con(numero: int) -> str:
            return f"\t{self.atajos[numero][0]}" if numero in self.atajos else ""

        self.u.AppendMenuW(m, MF_STRING, ID_ABRIR, f"Abrir JARVIS{con(ID_ATAJO)}")
        if ID_TEXTO in self.atajos:  # desde el menú no se puede: al abrirlo ya no hay nada seleccionado
            self.u.AppendMenuW(m, MF_STRING | MF_GRAYED, 0, f"Preguntar por el texto seleccionado{con(ID_TEXTO)}")
        self.u.AppendMenuW(m, MF_STRING | (MF_CHECKED if self.escucha.encendida else 0), ID_ESCUCHAR,
                           "Escuchar «Jarvis» con la ventana cerrada")
        self.u.AppendMenuW(m, MF_STRING | MF_GRAYED, 0, resumen())
        self.u.AppendMenuW(m, MF_SEPARATOR, 0, None)
        self.u.AppendMenuW(m, MF_STRING, ID_QUITAR, "Quitar el icono (JARVIS sigue abierto)")
        self.u.AppendMenuW(m, MF_STRING, ID_CERRAR, "Cerrar JARVIS del todo (sin él no hay recordatorios)")
        punto = wintypes.POINT()
        self.u.GetCursorPos(ctypes.byref(punto))
        self.u.SetForegroundWindow(self.hwnd)  # si no, el menú no se cierra al hacer clic fuera
        elegido = self.u.TrackPopupMenu(m, TPM_RIGHTBUTTON | TPM_RETURNCMD, punto.x, punto.y, 0, self.hwnd, None)
        self.u.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        self.u.DestroyMenu(m)
        if elegido == ID_ABRIR:
            self.abrir()
        elif elegido == ID_ESCUCHAR:
            self.alternar_escucha()
        elif elegido == ID_CERRAR:
            self.cerrar_todo()
        elif elegido == ID_QUITAR:
            self.u.DestroyWindow(self.hwnd)

    def _mensaje(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        try:
            if msg == WM_HOTKEY and wparam == ID_ATAJO or msg == WM_ABRIR:
                self.abrir()
                return 0
            if msg == WM_HOTKEY and wparam == ID_TEXTO:
                self.texto_seleccionado()
                return 0
            if msg == WM_ICONO:
                if lparam & 0xFFFF == WM_LBUTTONUP:
                    self.abrir()
                elif lparam & 0xFFFF == WM_RBUTTONUP:
                    self.menu()
                return 0
            if msg == self._barra:  # el Explorador se ha reiniciado: el icono hay que ponerlo otra vez
                self._icono(NIM_ADD)
                return 0
            if msg == WM_DESTROY:
                self.escucha.apagar()
                for numero in self.atajos:
                    self.u.UnregisterHotKey(hwnd, numero)
                self._icono(NIM_DELETE)
                self.u.PostQuitMessage(0)
                return 0
        except Exception:  # noqa: BLE001 - un fallo no puede tirar el bucle de mensajes
            log.exception("bandeja: fallo al atender el mensaje %#x", msg)
        return self.u.DefWindowProcW(hwnd, msg, wparam, lparam)

    def bucle(self) -> None:
        msg = wintypes.MSG()
        while self.u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            self.u.TranslateMessage(ctypes.byref(msg))
            self.u.DispatchMessageW(ctypes.byref(msg))


def main(argv: list[str]) -> None:
    from jarvis_ext import app, config

    if argv not in ([], ["--sin-ventana"]):
        raise SystemExit("uso: jarvisx bandeja [--sin-ventana]")
    _, k, _ = _api()
    mutex = k.CreateMutexW(None, False, MUTEX)  # noqa: F841 - vive hasta que acabe el proceso
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        if not argv:
            avisar_a_la_otra()
        return
    # Sin consola (pythonw) lo de cli.py no se ve: a un archivo, con el registro de jarvis_ext.
    fichero = logging.FileHandler(app.carpeta() / "bandeja.log", encoding="utf-8")
    fichero.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.getLogger("jarvis_ext").addHandler(fichero)
    try:
        cfg = config.cargar()
        bandeja = Bandeja(cfg.bandeja.atajo, config.raiz() / "OpenJarvis" / "frontend" / "public" / "favicon.ico",
                          atajo_texto=cfg.bandeja.atajo_texto)
        bandeja.crear()
    except (AtajoNoValido, ValueError, OSError) as exc:
        app.avisar(f"No se ha podido poner el icono de JARVIS: {exc}")
        raise SystemExit(1) from None
    if not argv:
        bandeja.abrir()
    if cfg.bandeja.escuchar:
        bandeja.alternar_escucha()
    bandeja.bucle()
