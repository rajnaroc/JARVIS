"""Avisos en el móvil con JARVIS cerrado allí: Web Push.

Cada aviso sale de este PC ya cifrado para ese navegador concreto (RFC 8291) y lo reparte el servicio de avisos de su
fabricante: Google en Android, Apple en iPhone, Mozilla en Firefox, Microsoft en Edge. Ese servicio ve que llega un aviso y a qué
hora, no lo que dice. Es la única forma que hay de despertar a un móvil; por eso viene apagado y se activa desde cada móvil.

Solo pueden pedirlos los dispositivos vinculados (remoto.py), y solo se manda a esos servicios: la dirección la da el
navegador y, sin esa lista, alguien podría usarla para que este PC llamara a cualquier sitio. Hace falta HTTPS.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import sqlite3
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import HTTPException, Request  # aquí: FastAPI lee las anotaciones como texto
from pydantic import BaseModel, Field

log = logging.getLogger("jarvis_ext.push")

SERVICIOS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")
CREDENCIAL = "JARVIS/avisos-movil"
# Quién manda el aviso, por si el servicio tuviera que contactar. Es la página del proyecto: nada tuyo.
CONTACTO = "https://github.com/open-jarvis/OpenJarvis"
CADUCA_S = 12 * 3600  # móvil apagado: después de esto, un recordatorio ya no sirve
OTRA_VEZ_S = 5.0  # un corte de red de un momento no deja al móvil sin aviso
MAX_TEXTO = 1000


def _b64(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode()


def _de_b64(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def _punto(clave: ec.EllipticCurvePrivateKey) -> bytes:
    return clave.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def cifrar(texto: bytes, p256dh: bytes, auth: bytes, *, propia: ec.EllipticCurvePrivateKey | None = None,
           sal: bytes | None = None) -> bytes:
    """RFC 8291 con un solo bloque «aes128gcm». `propia` y `sal` son de usar y tirar; solo los tests las ponen."""
    propia, sal = propia or ec.generate_private_key(ec.SECP256R1()), sal or os.urandom(16)
    publica = _punto(propia)
    secreto = propia.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh))

    def hkdf(largo: int, sal_: bytes, info: bytes, ikm: bytes) -> bytes:
        return HKDF(hashes.SHA256(), largo, sal_, info).derive(ikm)

    ikm = hkdf(32, auth, b"WebPush: info\0" + p256dh + publica, secreto)
    clave = hkdf(16, sal, b"Content-Encoding: aes128gcm\0", ikm)
    nonce = hkdf(12, sal, b"Content-Encoding: nonce\0", ikm)
    return sal + (4096).to_bytes(4, "big") + bytes([len(publica)]) + publica + AESGCM(clave).encrypt(nonce, texto + b"\x02", None)


def firma(clave: ec.EllipticCurvePrivateKey, destino: str, ahora: float) -> str:
    """VAPID (RFC 8292): dice al servicio que el aviso es de quien pidió la suscripción."""
    d = urlsplit(destino)
    partes = [{"typ": "JWT", "alg": "ES256"}, {"aud": f"{d.scheme}://{d.netloc}", "exp": int(ahora) + CADUCA_S, "sub": CONTACTO}]
    texto = ".".join(_b64(json.dumps(p, separators=(",", ":")).encode()) for p in partes)
    r, s = utils.decode_dss_signature(clave.sign(texto.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={texto}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={_b64(_punto(clave))}"


def servicio_valido(destino: str) -> bool:
    try:
        d = urlsplit(destino)
        puerto = d.port
    except ValueError:
        return False
    host = (d.hostname or "").lower()
    return (d.scheme == "https" and puerto in (None, 443) and not d.username and "\\" not in destino
            and any(host == s or s[0] == "." and host.endswith(s) for s in SERVICIOS))


def clave_del_pc() -> ec.EllipticCurvePrivateKey:
    """La clave con la que este PC firma sus avisos. Se crea la primera vez y vive en el Administrador de credenciales."""
    from jarvis_ext import nube

    if guardada := nube.leer_clave(CREDENCIAL):
        return ec.derive_private_key(int(guardada, 16), ec.SECP256R1())
    clave = ec.generate_private_key(ec.SECP256R1())
    nube.guardar_clave(f"{clave.private_numbers().private_value:064x}", CREDENCIAL)
    return clave


def _mandar(destino: str, cuerpo: bytes, cabeceras: dict[str, str]) -> int:
    import httpx

    return httpx.post(destino, content=cuerpo, headers=cabeceras, timeout=15, follow_redirects=False).status_code


class Avisos:
    """Qué dispositivos quieren avisos, y mandárselos."""

    def __init__(self, ruta: Path | str, vinculados: Callable[[], set[str]],
                 clave: Callable[[], ec.EllipticCurvePrivateKey] = clave_del_pc,
                 mandar: Callable[[str, bytes, dict[str, str]], int] = _mandar, otra_vez_s: float = OTRA_VEZ_S) -> None:
        self._vinculados, self._crear_clave, self._mandar, self._otra_vez_s = vinculados, clave, mandar, otra_vez_s
        self._clave: ec.EllipticCurvePrivateKey | None = None
        self._candado = threading.RLock()
        self._db = sqlite3.connect(str(ruta), check_same_thread=False, isolation_level=None, timeout=5)
        self._db.execute("CREATE TABLE IF NOT EXISTS push (dispositivo TEXT PRIMARY KEY, destino TEXT NOT NULL, "
                         "p256dh BLOB NOT NULL, auth BLOB NOT NULL)")

    def cerrar(self) -> None:
        self._db.close()

    def clave(self) -> ec.EllipticCurvePrivateKey:
        with self._candado:
            if self._clave is None:
                self._clave = self._crear_clave()
            return self._clave

    def activar(self, dispositivo: str, destino: str, p256dh: str, auth: str) -> None:
        """ValueError si no es una suscripción de verdad."""
        punto, secreto = _de_b64(p256dh), _de_b64(auth)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), punto)
        if len(secreto) != 16 or not servicio_valido(destino):
            raise ValueError("no es de un servicio de avisos conocido")
        with self._candado:
            self._db.execute("INSERT OR REPLACE INTO push VALUES (?, ?, ?, ?)", (dispositivo, destino, punto, secreto))

    def desactivar(self, dispositivo: str) -> None:
        with self._candado:
            self._db.execute("DELETE FROM push WHERE dispositivo = ?", (dispositivo,))

    def activos(self) -> set[str]:
        """Solo los que siguen vinculados: a uno revocado no se le manda nada más."""
        with self._candado:
            todos = {f[0] for f in self._db.execute("SELECT dispositivo FROM push")}
            for sobra in todos - (vinculados := self._vinculados()):
                self.desactivar(sobra)
        return todos & vinculados

    def enviar(self, titulo: str, texto: str, solo: str | None = None) -> int:
        """A cuántos dispositivos les ha llegado al servicio de avisos."""
        quienes = self.activos() & ({solo} if solo else self.activos())
        if not quienes:
            return 0
        with self._candado:
            filas = [f for f in self._db.execute("SELECT dispositivo, destino, p256dh, auth FROM push") if f[0] in quienes]
        cuerpo = json.dumps({"titulo": titulo[:100], "texto": texto[:MAX_TEXTO]}, ensure_ascii=False).encode()
        with ThreadPoolExecutor(max_workers=4) as hilos:  # uno que no contesta no retrasa a los demás
            return sum(hilos.map(lambda f: self._uno(*f, cuerpo), filas))

    def _uno(self, dispositivo: str, destino: str, p256dh: bytes, auth: bytes, cuerpo: bytes) -> bool:
        problema: object = ""
        for intento in range(2):
            if intento:
                time.sleep(self._otra_vez_s)
            try:
                codigo = self._mandar(destino, cifrar(cuerpo, p256dh, auth), {
                    "TTL": str(CADUCA_S), "Urgency": "high", "Content-Encoding": "aes128gcm",
                    "Content-Type": "application/octet-stream", "Authorization": firma(self.clave(), destino, time.time())})
            except Exception as exc:  # noqa: BLE001 - sin internet no puede fallar el aviso del PC
                problema = type(exc).__name__  # el mensaje puede llevar la dirección, que es secreta
                continue
            if codigo in (200, 201, 202, 204):
                return True
            problema = codigo
            if codigo in (404, 410):  # ha desinstalado la aplicación o ha quitado el permiso
                self.desactivar(dispositivo)
            if codigo < 500 and codigo != 429:
                break
        log.warning("no se ha podido avisar al móvil: %s", problema)
        return False


_actual: Avisos | None = None


def instalar(avisos: Avisos) -> None:
    global _actual
    _actual = avisos


def y_al_movil(en_el_pc: Callable[[str, str], bool]) -> Callable[[str, str], bool]:
    """El aviso sale en el PC y, a la vez, en los móviles que lo hayan pedido. True si ha llegado a algún sitio."""
    def avisar(titulo: str, texto: str) -> bool:
        enviados: list[int] = []
        hilo = threading.Thread(target=lambda: enviados.append(_actual.enviar(titulo, texto) if _actual else 0),
                                name="jarvis-push", daemon=True)
        hilo.start()
        if en_el_pc(titulo, texto):
            return True
        hilo.join()
        return any(enviados)

    return avisar


class _Claves(BaseModel):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class Suscripcion(BaseModel):
    """Lo que da `PushSubscription.toJSON()` en el navegador."""

    endpoint: str = Field(max_length=2000)
    keys: _Claves


def anadir_rutas(router: Any, avisos: Avisos) -> None:
    def este(request: Request) -> str:
        d = getattr(request.state, "dispositivo", None)
        if d is None:
            raise HTTPException(400, "En este PC los avisos ya salen en Windows")
        return str(d.id)

    @router.get("/push")
    def ver(request: Request) -> dict[str, Any]:
        yo = este(request)
        return {"clave": _b64(_punto(avisos.clave())), "activo": yo in avisos.activos()}

    @router.post("/push")
    def activar(s: Suscripcion, request: Request) -> dict[str, bool]:
        try:
            avisos.activar(este(request), s.endpoint, s.keys.p256dh, s.keys.auth)
        except ValueError:
            raise HTTPException(400, "Este navegador no usa un servicio de avisos que conozca") from None
        return {"activo": True}

    @router.delete("/push")
    def desactivar(request: Request) -> dict[str, bool]:
        avisos.desactivar(este(request))
        return {"activo": False}

    @router.post("/push/prueba")
    def probar(request: Request) -> dict[str, bool]:
        if not avisos.enviar("Prueba", "Los avisos llegan a este móvil.", solo=este(request)):
            raise HTTPException(502, "El servicio de avisos no lo ha aceptado")
        return {"enviado": True}
