"""Avisos en el móvil: cifrado según la norma, a quién se manda y a dónde."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from jarvis_ext import push

GOOGLE = "https://fcm.googleapis.com/fcm/send/abc"


def privada(texto: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(push._de_b64(texto), "big"), ec.SECP256R1())


def test_cifra_como_el_ejemplo_de_la_norma() -> None:
    """RFC 8291, apéndice A: con esas claves, el resultado tiene que ser exactamente ese."""
    sale = push.cifrar(
        b"When I grow up, I want to be a watermelon",
        push._de_b64("BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"),
        push._de_b64("BTBZMqHH6r4Tts7J_aSIgg"), propia=privada("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"),
        sal=push._de_b64("DGv6ra1nlYgDCS1FRnbzlw"))
    assert push._b64(sale) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_"
        "yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


class Movil:
    """Lo que hace el navegador: guarda su clave privada y descifra lo que le llega."""

    def __init__(self) -> None:
        self.clave, self.auth = ec.generate_private_key(ec.SECP256R1()), b"0123456789abcdef"
        self.p256dh = push._punto(self.clave)

    def suscripcion(self, destino: str = GOOGLE) -> dict:
        return {"endpoint": destino, "expirationTime": None, "keys": {"p256dh": push._b64(self.p256dh), "auth": push._b64(self.auth)}}

    def abrir(self, cuerpo: bytes) -> dict:
        sal, publica, cifrado = cuerpo[:16], cuerpo[21:86], cuerpo[86:]
        assert cuerpo[16:21] == (4096).to_bytes(4, "big") + b"\x41"
        secreto = self.clave.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), publica))

        def hkdf(n: int, s: bytes, info: bytes, k: bytes) -> bytes:
            return HKDF(hashes.SHA256(), n, s, info).derive(k)

        ikm = hkdf(32, self.auth, b"WebPush: info\0" + self.p256dh + publica, secreto)
        claro = AESGCM(hkdf(16, sal, b"Content-Encoding: aes128gcm\0", ikm)).decrypt(
            hkdf(12, sal, b"Content-Encoding: nonce\0", ikm), cifrado, None)
        assert claro[-1:] == b"\x02"
        return json.loads(claro[:-1])


@pytest.fixture
def e(tmp_path):
    e = SimpleNamespace(vinculados={"a", "b"}, mandado=[], codigo=201, clave=ec.generate_private_key(ec.SECP256R1()), quien="a")

    def mandar(destino, cuerpo, cabeceras):
        e.mandado.append((destino, cuerpo, cabeceras))
        if isinstance(e.codigo, Exception):
            raise e.codigo
        return e.codigo

    e.avisos = push.Avisos(tmp_path / "p.db", lambda: set(e.vinculados), lambda: e.clave, mandar, otra_vez_s=0)
    app, router = FastAPI(), APIRouter(prefix="/v1/jarvis")
    push.anadir_rutas(router, e.avisos)
    app.include_router(router)

    @app.middleware("http")
    async def puerta(request, seguir):
        request.state.dispositivo = SimpleNamespace(id=e.quien) if e.quien else None
        return await seguir(request)

    e.web = TestClient(app)
    yield e
    e.avisos.cerrar()


def test_del_movil_al_aviso(e) -> None:
    movil = Movil()
    antes = e.web.get("/v1/jarvis/push").json()
    assert antes == {"clave": push._b64(push._punto(e.clave)), "activo": False}
    assert e.web.post("/v1/jarvis/push", json=movil.suscripcion()).json() == {"activo": True}
    assert e.web.get("/v1/jarvis/push").json()["activo"] is True
    assert e.avisos.enviar("Recordatorio", "Sacar la pizza ñ") == 1
    (destino, cuerpo, cab), = e.mandado
    assert destino == GOOGLE and b"pizza" not in cuerpo
    assert movil.abrir(cuerpo) == {"titulo": "Recordatorio", "texto": "Sacar la pizza ñ"}
    assert cab["Content-Encoding"] == "aes128gcm" and cab["Urgency"] == "high" and int(cab["TTL"]) > 0


def test_la_firma_es_de_este_pc_y_no_dice_quien_eres(e) -> None:
    cabecera = push.firma(e.clave, GOOGLE, 1000.0)
    t, k = (p.split("=", 1)[1] for p in cabecera.removeprefix("vapid ").split(", "))
    cabeza, datos, firmado = t.split(".")
    assert json.loads(push._de_b64(datos)) == {"aud": "https://fcm.googleapis.com", "exp": 1000 + push.CADUCA_S, "sub": push.CONTACTO}
    assert json.loads(push._de_b64(cabeza)) == {"typ": "JWT", "alg": "ES256"} and push._de_b64(k) == push._punto(e.clave)
    f = push._de_b64(firmado)
    der = utils.encode_dss_signature(int.from_bytes(f[:32], "big"), int.from_bytes(f[32:], "big"))
    e.clave.public_key().verify(der, f"{cabeza}.{datos}".encode(), ec.ECDSA(hashes.SHA256()))
    with pytest.raises(InvalidSignature):
        e.clave.public_key().verify(der, b"otra cosa", ec.ECDSA(hashes.SHA256()))


@pytest.mark.parametrize("destino", [
    "http://fcm.googleapis.com/x", "https://fcm.googleapis.com:8000/x", "https://fcm.googleapis.com.malo.com/x", "https://127.0.0.1/x",
    "https://x@fcm.googleapis.com/x", "https://malo.com/fcm.googleapis.com", "https://xnotify.windows.com/x", "https://192.168.1.1/",
    "https://malo.com\\@fcm.googleapis.com/x", "ftp://fcm.googleapis.com/x", "https://fcm.googleapis.com:99999/x", "",
])
def test_no_se_llama_a_cualquier_sitio(e, destino) -> None:
    assert not push.servicio_valido(destino)
    assert e.web.post("/v1/jarvis/push", json=Movil().suscripcion(destino)).status_code == 400 and e.avisos.activos() == set()


@pytest.mark.parametrize("destino", [GOOGLE, "https://web.push.apple.com/Q", "https://wns2-am3p.notify.windows.com/w/?token=x",
                                     "https://updates.push.services.mozilla.com/wpush/v2/x"])
def test_los_servicios_de_verdad(destino) -> None:
    assert push.servicio_valido(destino)


def test_claves_de_mentira(e) -> None:
    s = Movil().suscripcion()
    for clave, valor in (("p256dh", "AAAA"), ("auth", "AAAA"), ("p256dh", "ñ"), ("p256dh", push._b64(b"\x04" + b"\1" * 64))):
        assert e.web.post("/v1/jarvis/push", json={**s, "keys": {**s["keys"], clave: valor}}).status_code == 400
    assert e.avisos.activos() == set()


def test_a_uno_revocado_no_se_le_manda_nada(e) -> None:
    e.avisos.activar("a", GOOGLE, *Movil().suscripcion()["keys"].values())
    e.vinculados = {"b"}
    assert e.avisos.enviar("x", "secreto") == 0 and e.mandado == []
    e.vinculados = {"a", "b"}  # aunque volviera a aparecer con el mismo número, tendría que pedirlo otra vez
    assert e.avisos.activos() == set()


@pytest.mark.parametrize(("codigo", "sigue"), [(410, False), (404, False), (500, True), (OSError("sin red"), True)])
def test_si_el_servicio_no_lo_quiere(e, codigo, sigue) -> None:
    e.avisos.activar("a", GOOGLE, *Movil().suscripcion()["keys"].values())
    e.codigo = codigo
    assert e.avisos.enviar("x", "y") == 0 and ("a" in e.avisos.activos()) is sigue
    assert len(e.mandado) == (2 if sigue else 1)  # un corte de un momento se vuelve a intentar


def test_el_aviso_sale_en_los_dos_sitios(e, monkeypatch) -> None:
    monkeypatch.setattr(push, "_actual", None)
    en_pc: list = []
    avisar = push.y_al_movil(lambda t, x: en_pc.append((t, x)) is None)
    assert avisar("Recordatorio", "pan") and en_pc == [("Recordatorio", "pan")]
    push.instalar(e.avisos)
    e.avisos.activar("a", GOOGLE, *Movil().suscripcion()["keys"].values())
    assert avisar("Recordatorio", "pan")
    solo_movil = push.y_al_movil(lambda _t, _x: False)
    assert solo_movil("Recordatorio", "pan")
    e.codigo = 500
    assert not solo_movil("Recordatorio", "pan")  # en ningún sitio: recordatorios.py lo vuelve a intentar


def test_si_el_movil_tarda_el_pc_no_espera(monkeypatch) -> None:
    class Lento:
        def enviar(self, *_a) -> int:
            time.sleep(1.5)
            return 1

    monkeypatch.setattr(push, "_actual", Lento())
    inicio = time.monotonic()
    assert push.y_al_movil(lambda _t, _x: True)("a", "b") and time.monotonic() - inicio < 0.5


def test_la_prueba_va_solo_a_ese_movil(e) -> None:
    e.avisos.activar("a", GOOGLE + "a", *Movil().suscripcion()["keys"].values())
    e.avisos.activar("b", GOOGLE + "b", *Movil().suscripcion()["keys"].values())
    assert e.web.post("/v1/jarvis/push/prueba").json() == {"enviado": True}
    assert [m[0] for m in e.mandado] == [GOOGLE + "a"]
    assert e.avisos.enviar("x", "y") == 2
    assert e.web.request("DELETE", "/v1/jarvis/push").json() == {"activo": False} and e.avisos.activos() == {"b"}
    assert e.web.post("/v1/jarvis/push/prueba").status_code == 502


def test_en_el_pc_no_hacen_falta(e) -> None:
    e.quien = None
    assert e.web.get("/v1/jarvis/push").status_code == 400
    assert e.web.post("/v1/jarvis/push", json=Movil().suscripcion()).status_code == 400


def test_un_movil_que_no_contesta_no_retrasa_al_otro(tmp_path) -> None:
    llego: dict[str, float] = {}

    def mandar(destino, _c, _h):
        time.sleep(0.6 if destino.endswith("lento") else 0)
        llego[destino] = time.monotonic()
        return 201

    clave = ec.generate_private_key(ec.SECP256R1())
    a = push.Avisos(tmp_path / "p.db", lambda: {"a", "b"}, lambda: clave, mandar)
    for quien, destino in (("a", GOOGLE + "lento"), ("b", GOOGLE + "vivo")):
        a.activar(quien, destino, *Movil().suscripcion()["keys"].values())
    inicio = time.monotonic()
    assert a.enviar("x", "y") == 2 and llego[GOOGLE + "vivo"] - inicio < 0.5
    a.cerrar()


def test_la_clave_se_crea_una_vez_y_se_guarda(monkeypatch) -> None:
    from jarvis_ext import nube

    guardadas: dict[str, str] = {}
    monkeypatch.setattr(nube, "leer_clave", guardadas.get)
    monkeypatch.setattr(nube, "guardar_clave", lambda clave, nombre: guardadas.update({nombre: clave}))
    una, otra = push.clave_del_pc(), push.clave_del_pc()
    assert push._punto(una) == push._punto(otra) and list(guardadas) == [push.CREDENCIAL]
