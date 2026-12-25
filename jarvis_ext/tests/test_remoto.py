"""Quién entra y quién no. La puerta se prueba con una aplicación mínima detrás."""

from __future__ import annotations

import contextlib
import threading

import pytest
from fastapi import APIRouter, FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from jarvis_ext import remoto

PC = "pc.red.ts.net"
SERVE = {"x-forwarded-for": "100.64.0.7", "x-forwarded-proto": "https", "tailscale-user-login": "ana@example.com"}


class Reloj:
    ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora


@pytest.fixture
def e(tmp_path):
    class E:
        reloj = Reloj()
        avisos: list = []
        disp = remoto.Dispositivos(tmp_path / "d.db", reloj)

        def cliente(self, host=PC, cabeceras=SERVE, ip="127.0.0.1"):
            return TestClient(self.app, base_url=f"https://{host}", headers=cabeceras, client=(ip, 5))

        def local(self, **k):
            return self.cliente("localhost:8000", {}, **k)

        def vinculado(self):
            c = self.cliente()
            r = c.post("/v1/jarvis/vincular", json={"codigo": self.disp.nuevo_codigo(), "nombre": "Móvil"})
            assert r.status_code == 200, r.text
            return c

    e = E()
    e.avisos = []
    e.app = FastAPI()
    router = APIRouter(prefix="/v1/jarvis")
    remoto.anadir_rutas(router, e.disp, lambda *a: e.avisos.append(a))
    e.app.include_router(router)

    @e.app.websocket("/v1/ws")
    async def ws(w: WebSocket) -> None:
        await w.accept()
        with contextlib.suppress(WebSocketDisconnect):
            while True:
                await w.send_text(await w.receive_text())

    @e.app.api_route("/{ruta:path}", methods=["GET", "POST", "DELETE"])
    def todo(ruta: str) -> str:
        return "dentro"

    e.app.add_middleware(remoto.Puerta, dispositivos=e.disp, nombres=lambda: frozenset({PC, "pc"}))
    yield e
    e.disp.cerrar()


# --- este PC ----------------------------------------------------------------

def test_este_pc_entra_como_siempre(e) -> None:
    assert e.local().get("/v1/models").json() == "dentro"
    assert e.local().post("/v1/approvals/1/approve", headers={"origin": "http://localhost:8000"}).status_code == 200


@pytest.mark.parametrize("origen", ["https://mala.example", "null", "http://localhost.mala.example", "http://pc.red.ts.net",
                                    "http://localhost:5173", "http://127.0.0.1:18001", "http://localhost"])
def test_otra_pagina_no_puede_aprobar_ni_leer(e, origen) -> None:
    """Tampoco la web de un proyecto en pruebas, que está en otro puerto de este PC."""
    assert e.local().post("/v1/approvals/1/approve", headers={"origin": origen}).status_code == 403
    assert e.local().get("/v1/jarvis/recuerdos", headers={"origin": origen}).status_code == 403


def test_formulario_de_otra_pagina_sin_origen(e) -> None:
    for sitio, codigo in (("cross-site", 403), ("same-site", 403), ("same-origin", 200), ("none", 200)):
        assert e.local().post("/v1/x", headers={"sec-fetch-site": sitio}).status_code == codigo, sitio


def test_dominio_que_apunta_a_este_pc(e) -> None:
    assert e.cliente("mala.example", {}).get("/v1/models").status_code == 400


def test_decir_que_eres_local_no_sirve_desde_fuera(e) -> None:
    for c in SERVE:
        assert e.cliente("localhost", {c: "127.0.0.1"}).get("/v1/models").status_code == 400
    assert e.cliente("localhost", {}, ip="192.168.1.9").get("/v1/models").status_code == 403


# --- desde fuera ------------------------------------------------------------

@pytest.mark.parametrize("ruta", ["/v1/models", "/v1/jarvis/estado", "/v1/jarvis/dispositivos", "/api/research", "/metrics",
                                  "/docs", "/openapi.json", "/health", "/assets/index.js", "/webhooks/x", "/", "//v1/models"])
def test_sin_vincular_no_se_ve_nada(e, ruta) -> None:
    c = e.cliente()
    assert c.get(ruta).status_code == 401
    assert c.post(ruta).status_code == 401
    navegador = c.get(ruta, headers={"accept": "text/html"})
    assert "dentro" not in navegador.text
    assert navegador.status_code == 401 or "no está vinculado" in navegador.text


def test_internet_nunca(e) -> None:
    c = e.vinculado()
    assert c.get("/v1/models").status_code == 200
    assert c.get("/v1/models", headers={"tailscale-funnel-request": "?1"}).status_code == 403
    assert e.local().get("/", headers={"tailscale-funnel-request": "?1"}).status_code == 403


def test_con_la_ip_que_pone_uvicorn(e) -> None:
    """uvicorn cambia la IP de origen por la de x-forwarded-for: lo reenviado entra igual, pero con sesión."""
    c = e.cliente(ip="100.64.0.7")
    assert c.get("/v1/models").status_code == 401
    assert c.post("/v1/jarvis/vincular", json={"codigo": e.disp.nuevo_codigo(), "nombre": "x"}).status_code == 200
    assert c.get("/v1/models").status_code == 200


def test_otro_nombre_desde_fuera(e) -> None:
    assert e.cliente("otro.red.ts.net").get("/").status_code == 400


def test_vincular_da_sesion_y_avisa(e) -> None:
    c = e.cliente()
    codigo = remoto.con_espacio(e.disp.nuevo_codigo()).lower()  # como lo escribiría una persona
    r = c.post("/v1/jarvis/vincular", json={"codigo": codigo, "nombre": "  Mi   móvil "})
    galleta = r.headers["set-cookie"].lower()
    assert "httponly" in galleta and "secure" in galleta and "samesite=lax" in galleta
    assert c.get("/v1/models").json() == "dentro"
    este = c.get("/v1/jarvis/dispositivos").json()
    assert este["local"] is False and este["este"]["nombre"] == "Mi móvil" and "dispositivos" not in este
    assert este["este"]["usuario"] == "ana@example.com"
    assert len(e.avisos) == 1 and "Mi móvil" in e.avisos[0][1]
    assert c.post("/v1/x", headers={"origin": f"https://{PC}"}).status_code == 200
    assert c.post("/v1/x", headers={"origin": "https://mala.example"}).status_code == 403


def test_el_codigo_vale_una_vez(e) -> None:
    codigo = e.disp.nuevo_codigo()
    assert e.disp.vincular(codigo, "a") and e.disp.vincular(codigo, "b") is None


def test_dos_a_la_vez_con_el_mismo_codigo(e) -> None:
    codigo, salidas = e.disp.nuevo_codigo(), []
    hilos = [threading.Thread(target=lambda: salidas.append(e.disp.vincular(codigo, "x"))) for _ in range(8)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert len([s for s in salidas if s]) == 1


def test_el_codigo_caduca_y_no_se_puede_adivinar(e) -> None:
    codigo = e.disp.nuevo_codigo()
    e.reloj.ahora += remoto.CODIGO_S
    assert e.disp.vincular(codigo, "a") is None
    codigo = e.disp.nuevo_codigo()
    for _ in range(remoto.CODIGO_FALLOS):
        assert e.disp.vincular("AAAAAAAA", "a") is None
    assert e.disp.vincular(codigo, "a") is None  # ya ni con el bueno
    assert e.disp.vincular("", "a") is None


def test_revocar_echa_al_momento(e) -> None:
    c = e.vinculado()
    id_ = e.local().get("/v1/jarvis/dispositivos").json()["dispositivos"][0]["id"]
    with c.websocket_connect(f"wss://{PC}/v1/ws") as ws:
        ws.send_text("hola")
        assert ws.receive_text() == "hola"
        assert e.local().delete(f"/v1/jarvis/dispositivos/{id_}").status_code == 200
        ws.send_text("sigo")
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()
    assert c.get("/v1/models").status_code == 401


def test_un_dispositivo_solo_se_gestiona_a_si_mismo(e) -> None:
    a, b = e.vinculado(), e.vinculado()
    ida, idb = (c.get("/v1/jarvis/dispositivos").json()["este"]["id"] for c in (a, b))
    assert a.post("/v1/jarvis/dispositivos/codigo").status_code == 403  # no puede meter a otros
    assert a.delete(f"/v1/jarvis/dispositivos/{idb}").status_code == 403
    assert a.delete(f"/v1/jarvis/dispositivos/{ida}").status_code == 200
    assert a.get("/v1/models").status_code == 401 and b.get("/v1/models").status_code == 200


@pytest.mark.parametrize(("quien", "host", "origen", "entra"), [
    ("vinculado", PC, f"https://{PC}", True), ("vinculado", PC, "https://mala.example", False),
    ("cliente", PC, f"https://{PC}", False), ("local", "localhost:8000", "http://localhost:8000", True),
    ("local", "localhost:8000", "https://mala.example", False), ("local", "localhost:8000", "http://localhost:5173", False)])
def test_websocket(e, quien, host, origen, entra) -> None:
    c = getattr(e, quien)()
    conectar = c.websocket_connect(f"wss://{host}/v1/ws", headers={"origin": origen})
    if not entra:
        with pytest.raises(WebSocketDisconnect), conectar:
            pass
        return
    with conectar as ws:
        ws.send_text("hola")
        assert ws.receive_text() == "hola"


def test_sin_usarse_caduca(e) -> None:
    c = e.vinculado()
    e.reloj.ahora += remoto.SIN_USO_S - 1
    assert c.get("/v1/models").status_code == 200
    e.reloj.ahora += remoto.SIN_USO_S + 1
    assert c.get("/v1/models").status_code == 401 and e.disp.lista() == []


def test_no_se_guardan_secretos(e, tmp_path) -> None:
    codigo = e.disp.nuevo_codigo()
    assert codigo.encode() not in (tmp_path / "d.db").read_bytes()
    clave = e.disp.vincular(codigo, "a")
    assert clave.encode() not in (tmp_path / "d.db").read_bytes()


def test_cookie_rara_no_rompe(e) -> None:
    for v in ("jarvis_dispositivo", "\x01=;;", "jarvis_dispositivo=ñ", "a=b; jarvis_dispositivo="):
        assert e.cliente(cabeceras={**SERVE, "cookie": v.encode("latin-1")}).get("/v1/models").status_code == 401


# --- Tailscale --------------------------------------------------------------

def falso(monkeypatch, https: bool):
    """Un `tailscale` que recuerda lo que se publica."""
    import json

    estado: dict = {"Web": {"pc.red.ts.net:9000": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}}}
    ordenes = []

    def correr(*args, espera_s=20):
        ordenes.append(args)
        if args == ("status", "--json"):
            return json.dumps({"BackendState": "Running", "Self": {"DNSName": "PC.red.ts.net."},
                               "CertDomains": ["x"] if https else None})
        if args == ("serve", "status", "--json"):
            return json.dumps(estado)
        puerto = "443" if "--https=443" in args else "80"
        if args[-1] == "off":
            del estado["Web"][f"pc.red.ts.net:{puerto}"]
        else:
            estado["Web"][f"pc.red.ts.net:{puerto}"] = {"Handlers": {"/": {"Proxy": args[-1]}}}
        return ""

    monkeypatch.setattr(remoto, "_tailscale", correr)
    return estado, ordenes


@pytest.mark.parametrize(("https", "direccion"), [(True, "https://pc.red.ts.net"), (False, "http://pc.red.ts.net")])
def test_activar_y_desactivar_respeta_lo_demas(monkeypatch, https, direccion) -> None:
    estado, ordenes = falso(monkeypatch, https)
    assert remoto.publicado() is None
    assert remoto.activar() == direccion == remoto.activar()
    assert remoto.desactivar() and not remoto.desactivar()
    assert list(estado["Web"]) == ["pc.red.ts.net:9000"]
    assert not any("funnel" in a for o in ordenes for a in o)


def test_pasa_de_http_a_https_cuando_se_puede(monkeypatch, tmp_path) -> None:
    estado, _ = falso(monkeypatch, False)
    disp = remoto.Dispositivos(tmp_path / "x.db")
    assert "admin/dns" in remoto._consola("activar", [], disp) and "admin/dns" in remoto._consola("estado", [], disp)
    otro, _ = falso(monkeypatch, True)
    otro["Web"].update(estado["Web"])
    sale = remoto._consola("activar", [], disp)
    assert "https://pc.red.ts.net" in sale and "ha cambiado" in sale and "admin/dns" not in sale
    assert sorted(otro["Web"]) == ["pc.red.ts.net:443", "pc.red.ts.net:9000"]
    assert "ha cambiado" not in remoto._consola("activar", [], disp)
    disp.cerrar()


def test_con_funnel_se_niega(monkeypatch) -> None:
    estado, _ = falso(monkeypatch, True)
    estado["AllowFunnel"] = {"pc.red.ts.net:443": True}
    with pytest.raises(remoto.ErrorRemoto, match="Internet"):
        remoto.activar()


def test_nombres_se_vuelven_a_preguntar_si_fallan() -> None:
    reloj, veces = Reloj(), []

    def leer():
        veces.append(1)
        if len(veces) == 1:
            raise remoto.ErrorRemoto("apagado")
        return remoto.Red(PC, True)

    n = remoto.Nombres(leer, reloj)
    assert n() == n() == frozenset() and len(veces) == 1
    reloj.ahora += 30
    assert n() == {PC, "pc"}
