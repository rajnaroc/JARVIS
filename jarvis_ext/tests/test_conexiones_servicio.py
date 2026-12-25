"""Conectar, poner al día, buscar y quitar, y las rutas de la página. Sin Internet y sin tocar las credenciales de verdad."""

from __future__ import annotations

import datetime as dt
import json
import threading
import time

import pytest
from fastapi import APIRouter, FastAPI, Request
from fastapi.testclient import TestClient
from openjarvis.connectors import news_rss
from openjarvis.connectors._stubs import Document
from openjarvis.connectors.store import KnowledgeStore

from jarvis_ext import google
from jarvis_ext.conexiones import fuentes, meteo, rutas, servicio
from jarvis_ext.conexiones.fuentes import ErrorConexion
from jarvis_ext.config import JarvisConfig, PermisosConfig
from test_conexiones_fuentes import ANDROID, RSS

CLAVE = "ghp_ClaveInventadaParaLosTests123456"


class Reloj:
    ahora = 1_798_200_000.0  # 25-dic-2026

    def __call__(self) -> float:
        return self.ahora


@pytest.fixture
def caja(monkeypatch):
    """El Administrador de credenciales, en un diccionario."""
    d: dict[str, str] = {}
    monkeypatch.setattr(servicio.nube, "leer_clave", d.get)
    monkeypatch.setattr(servicio.nube, "guardar_clave", lambda c, n: d.__setitem__(n, c))
    monkeypatch.setattr(servicio.nube, "borrar_clave", lambda n: d.pop(n, None) is not None)
    google._olvidar()
    yield d
    google._olvidar()


@pytest.fixture
def casa(tmp_path, caja):
    (tmp_path / "mias").mkdir()
    cfg = JarvisConfig(permisos=PermisosConfig(rutas_lectura=[str(tmp_path / "mias")]))
    c = servicio.Conexiones(cfg, tmp_path / "oj", reloj=Reloj())
    (tmp_path / "oj").mkdir()
    yield c
    c.cerrar()
    quieta(c)


def quieta(c, segundos=10.0):
    """Espera a que no se esté poniendo nada al día."""
    fin = time.monotonic() + segundos
    while True:
        with c._candado:
            if not c._trabajos and not c._google:
                return c.ver()
        assert time.monotonic() < fin, "no acaba"
        time.sleep(0.01)


def otra_vez(c):
    """Como si se cerrara JARVIS y se volviera a abrir."""
    return servicio.Conexiones(c.cfg, c.carpeta, reloj=c._reloj)


# ── Documentos ──


def test_tus_carpetas_de_principio_a_fin(casa, tmp_path):
    mias = tmp_path / "mias"
    (mias / "coche.md").write_text("La ITV caduca en marzo.\n\nEl seguro lo lleva Mapfre.", encoding="utf-8")
    with pytest.raises(ErrorConexion, match="no puede leer"):
        casa.conectar("documentos", {"carpetas": [str(tmp_path)]})  # no está autorizada
    assert not casa.ver()["documentos"]["conectada"]

    (mias / "dentro").mkdir()
    casa.conectar("documentos", {"carpetas": [str(mias), str(mias / "dentro")]})
    d = quieta(casa)["documentos"]
    assert d["carpetas"] == [str(mias)] and d["guardados"] == 1 and d["al_dia"] and not d["error"]
    assert casa.buscar("¿cuándo me caduca la ITV?", servicio.PRIVADAS)[0]["url"] == str(mias / "coche.md")

    # Al volver a abrir sigue conectada, y borrar un archivo lo quita de la búsqueda.
    c = otra_vez(casa)
    (mias / "coche.md").unlink()
    (mias / "casa.txt").write_text("La caldera se revisa en octubre", encoding="utf-8")
    assert c.actualizar("documentos") and quieta(c)["documentos"]["guardados"] == 1
    assert not c.buscar("ITV", servicio.PRIVADAS) and c.buscar("calderas", servicio.PRIVADAS)

    c.conectar("documentos", {"carpetas": []})  # ninguna: es quitarla
    v = quieta(c)
    assert not v["documentos"]["conectada"] and v["documentos"]["guardados"] == 0 and not c.buscar("caldera", servicio.PRIVADAS)


def test_un_titulo_o_una_fecha_nuevos_tambien_se_guardan(casa, monkeypatch):
    aviso = {"id": "7", "reason": "mention", "updated_at": "2026-12-20T09:00:00Z", "subject": {"title": "No carga", "type": "Issue", "url": ""}, "repository": {}}
    monkeypatch.setattr(fuentes, "entrar_en_github", lambda clave: "inventado")
    monkeypatch.setattr(fuentes.github_notifications, "_github_api_get", lambda clave, params: [aviso])
    casa.conectar("github", {"clave": CLAVE})
    quieta(casa)
    aviso |= {"updated_at": "2026-12-25T09:00:00Z", "subject": {"title": "No carga en el móvil", "type": "Issue", "url": ""}}
    casa.actualizar("github")
    quieta(casa)
    (r,) = casa.buscar("", ("github",))
    assert r["title"] == "No carga en el móvil" and r["timestamp"].startswith("2026-12-25") and casa.buscar("móvil", ("github",))


# ── Noticias ──


@pytest.fixture
def medios(monkeypatch):
    paginas = {"https://diario.test/rss": RSS}
    monkeypatch.setattr(news_rss, "_fetch_feed", lambda url: paginas[url])
    return paginas


def test_las_noticias_se_ponen_al_dia_una_y_otra_vez(casa, medios):
    casa.conectar("noticias", {"medios": ["https://diario.test/rss"]})
    v = quieta(casa)["noticias"]
    assert v["medios"] == [{"nombre": "El Diario Inventado", "url": "https://diario.test/rss"}] and v["guardados"] == 2 and not v["error"]
    for _ in range(2):  # la segunda vez es la que fallaba
        assert casa.actualizar("noticias") and quieta(casa)["noticias"]["error"] == ""
    assert casa.ver()["noticias"]["guardados"] == 2

    medios["https://otro.test/rss"] = RSS.replace("El Diario   Inventado", "Otro").replace("diario.test/", "otro.test/")
    casa.conectar("noticias", {"medios": ["https://otro.test/rss"]})  # lo del que ya no sigues, fuera
    assert quieta(casa)["noticias"]["guardados"] == 2 and {r["author"] for r in casa.buscar("", ("noticias",))} == {"Otro"}

    casa._reloj.ahora += 40 * 86_400
    medios["https://otro.test/rss"] = "<rss><channel><title>Otro</title></channel></rss>"
    casa.actualizar("noticias")
    assert quieta(casa)["noticias"]["guardados"] == 0  # caducadas


def test_se_pone_al_dia_solo_cuando_toca(casa, medios, monkeypatch):
    casa.conectar("noticias", {"medios": ["https://diario.test/rss"]})
    quieta(casa)
    casa._reloj.ahora = time.time()
    assert casa.repasar() == []
    casa._reloj.ahora += servicio.CADA_S["noticias"] + 1
    c = otra_vez(casa)  # también si ha estado apagado
    assert c.repasar() == ["noticias"]
    quieta(c)
    # Si falla no espera una hora entera, pero tampoco insiste a cada minuto.
    medios.clear()
    c._reloj.ahora += servicio.CADA_S["noticias"] + 1
    monkeypatch.setattr(news_rss, "_fetch_feed", lambda url: (_ for _ in ()).throw(ValueError("caído")))
    assert c.repasar() == ["noticias"] and "ningún medio" in quieta(c)["noticias"]["error"]
    c._reloj.ahora += 60
    assert c.repasar() == []
    c._reloj.ahora += servicio.REINTENTO_S
    assert c.repasar() == ["noticias"]
    quieta(c)


def test_cambiar_los_ajustes_mientras_se_pone_al_dia(casa, monkeypatch):
    dentro, seguir = threading.Event(), threading.Event()

    def lento(url):
        if url == "https://lento.test/rss":
            dentro.set()
            assert seguir.wait(5)
        return RSS

    monkeypatch.setattr(news_rss, "_fetch_feed", lento)
    monkeypatch.setattr(fuentes, "medio", lambda d: {"nombre": d.split("/")[2], "url": d})
    casa.conectar("noticias", {"medios": ["https://lento.test/rss"]})
    assert dentro.wait(5) and casa.ver()["noticias"]["actualizando"] and not casa.actualizar("noticias")
    casa.conectar("noticias", {"medios": ["https://otro.test/rss"]})
    seguir.set()
    assert quieta(casa)["noticias"]["guardados"] == 2 and {r["author"] for r in casa.buscar("", ("noticias",))} == {"otro.test"}

    dentro.clear(), seguir.clear()
    casa.conectar("noticias", {"medios": ["https://lento.test/rss"]})
    assert dentro.wait(5)
    casa.quitar("noticias")
    seguir.set()
    v = quieta(casa)["noticias"]
    assert v["guardados"] == 0 and not v["conectada"] and not v["error"]


# ── GitHub y Notion ──


def test_la_clave_va_al_administrador_de_credenciales(casa, caja, monkeypatch):
    monkeypatch.setattr(fuentes, "entrar_en_github", lambda clave: "inventado")
    monkeypatch.setattr(fuentes.github_notifications, "_github_api_get", lambda clave, params: [])
    for mala in ("", "corta", "con espacios dentro de la clave"):
        with pytest.raises(ErrorConexion, match="no parece una clave"):
            casa.conectar("github", {"clave": mala})
    casa.conectar("github", {"clave": f" {CLAVE}\n"})
    v = quieta(casa)["github"]
    assert caja == {"JARVIS/github": CLAVE} and v["cuenta"] == "inventado" and v["conectada"] and not v["error"]
    for ruta in casa.carpeta.iterdir():
        assert CLAVE.encode() not in ruta.read_bytes(), ruta
    assert CLAVE not in json.dumps(casa.ver())

    caja.clear()  # borrada desde Windows
    casa.actualizar("github")
    assert "Falta la clave" in quieta(casa)["github"]["error"]
    caja["JARVIS/github"] = CLAVE
    casa.quitar("github")
    assert not caja and not quieta(casa)["github"]["conectada"]


def test_si_la_clave_no_vale_no_cambia_nada(casa, caja, monkeypatch):
    def no(clave):
        raise ErrorConexion("Notion no acepta esa clave")
    monkeypatch.setattr(fuentes, "entrar_en_notion", no)
    with pytest.raises(ErrorConexion):
        casa.conectar("notion", {"clave": CLAVE})
    assert not caja and not casa.ver()["notion"]["conectada"]


# ── Lo que subes ──


def test_un_chat_de_whatsapp(casa):
    nombre = "Chat de WhatsApp con Lucía Prado.txt"
    assert casa.guardar_archivo(nombre, ANDROID.encode()) == {"tipo": "whatsapp", "nombre": "Lucía Prado", "mensajes": 3}
    casa.guardar_archivo(nombre, (ANDROID + "\n27/12/26, 9:00 - Marcos: Llego tarde").encode())  # el mismo, exportado más tarde
    (chat,) = casa.ver()["whatsapp"]["chats"]
    assert chat["nombre"] == "Lucía Prado" and chat["desde"].startswith("2026-12-2") and chat["hasta"] > chat["desde"]
    r = casa.buscar("mesa para cuatro sábado", ("whatsapp",))
    assert "El sábado a las 21:00" in "".join(x["content"] for x in r) and r[0]["title"] == "Lucía Prado"
    assert len(casa.buscar("", ("whatsapp",))) == 3  # un documento por día, sin repetir
    assert casa.borrar_archivo(chat["id"]) and not casa.borrar_archivo(chat["id"]) and not casa.ver()["whatsapp"]["chats"]


def test_un_documento_suelto(casa):
    assert casa.guardar_archivo("Garantía.txt", "La lavadora tiene garantía hasta 2028".encode())["nombre"] == "Garantía.txt"
    casa.guardar_archivo("Garantía.txt", "La lavadora tiene garantía hasta 2029".encode())  # lo sustituye
    (a,) = casa.ver()["documentos"]["archivos"]
    (r,) = casa.buscar("garantias de la lavadora", ("archivos",))
    assert "2029" in r["content"] and casa.borrar_archivo(a["id"]) and not casa.buscar("lavadora", ("archivos",))
    assert casa.guardar_texto("", "Primera línea\nresto")["nombre"] == "Primera línea"


@pytest.mark.parametrize("nombre, datos, dice", [
    ("a.exe", b"MZ", "no lo sé leer"), ("a.zip", b"PK", "ningún chat"), ("a.pdf", b"no es un pdf", "está dañado"), ("a.txt", b"  \n", "no tiene texto"),
])
def test_lo_que_no_vale_se_explica(casa, nombre, datos, dice):
    with pytest.raises(ErrorConexion, match=dice) as e:
        casa.guardar_archivo(nombre, datos)
    assert "jarvis-" not in str(e.value)  # ni rastro de la carpeta temporal


def test_demasiado_grande(casa, monkeypatch):
    monkeypatch.setattr(servicio, "MAX_SUBIDA", 10)
    with pytest.raises(ErrorConexion, match="Pesa demasiado"):
        casa.guardar_archivo("a.txt", b"x" * 11)


# ── Buscar ──


def test_busca_como_se_pregunta(casa):
    textos = {"Luz": "Factura de la luz de noviembre: 63,20 euros", "Agua": "Facturas del agua: 21 euros", "Receta": "Tortilla de patatas con cebolla"}
    casa._guardar([Document(doc_id=f"archivos:{n}", source="archivos", doc_type="document", title=n, content=t,
                            timestamp=dt.datetime(2026, 12, i + 1, tzinfo=dt.UTC)) for i, (n, t) in enumerate(textos.items())])

    def titulos(q, **k):
        return [r["title"] for r in casa.buscar(q, servicio.PRIVADAS, **k)]

    assert titulos("¿Cuánto fue la factura de la luz?")[0] == "Luz" and set(titulos("factura")) == {"Luz", "Agua"} == set(titulos("facturas"))
    assert titulos("tortillas") == ["Receta"] and titulos("¿y tú?") == ["Receta", "Agua", "Luz"]  # sin nada que buscar: lo último
    assert titulos("factura", dias=23.5) == ["Agua"] and casa.buscar("factura", ("noticias",)) == [] and titulos('"; DROP TABLE -- factura*') != []
    assert casa.buscar("luz", ("archivos",))[0]["cuando"].tzinfo is not None


def test_como_mucho_dos_trozos_de_cada_documento(casa):
    casa.guardar_texto("Largo", "\n\n".join(f"La reforma, parte {i}. " + "palabra " * 80 for i in range(9)))
    casa.guardar_texto("Corto", "La reforma")
    assert sorted(r["title"] for r in casa.buscar("reforma", ("archivos",))) == ["Corto", "Largo", "Largo"]


# ── Restos de la página de antes ──


def test_borra_lo_que_dejo_la_pagina_de_antes(casa):
    (casa.carpeta / "connectors").mkdir()
    (casa.carpeta / "connectors" / "spotify.json").write_text("{}")
    with KnowledgeStore(casa.carpeta / "knowledge.db") as a:
        a.store("algo", source="hackernews", doc_id="hackernews:1")
    casa.guardar_texto("Mío", "se queda")
    assert casa.ver()["restos"] == {"claves": ["spotify"], "guardados": 1}
    casa.borrar_restos()
    v = casa.ver()
    assert v["restos"] == {"claves": [], "guardados": 0} and len(v["documentos"]["archivos"]) == 1


# ── Rutas ──


@pytest.fixture
def web(casa, monkeypatch):
    servicio.instalar(casa)
    app, router = FastAPI(), APIRouter(prefix="/v1/jarvis")
    rutas.anadir_rutas(router)
    app.include_router(router)
    app.include_router(rutas.cerradas())
    desde = {"dispositivo": None}

    @app.middleware("http")
    async def puerta(request: Request, call_next):
        request.state.dispositivo = desde["dispositivo"]
        return await call_next(request)

    cliente = TestClient(app)
    cliente.desde = desde
    yield cliente
    servicio.instalar(None)


def test_las_claves_y_las_carpetas_solo_desde_el_pc(web):
    web.desde["dispositivo"] = "movil"
    for id_ in ("google", "documentos", "github", "notion"):
        assert web.put(f"/v1/jarvis/conexiones/{id_}", json={}).status_code == 403
        assert web.delete(f"/v1/jarvis/conexiones/{id_}").status_code == 403
    assert web.delete("/v1/jarvis/conexiones/restos").status_code == 403
    assert web.get("/v1/jarvis/conexiones").json()["en_el_pc"] is False
    # Subir un chat desde el móvil es justo lo natural: ahí es donde se exporta.
    r = web.post("/v1/jarvis/conexiones/archivos", files={"archivo": ("Chat de WhatsApp con Piso.txt", ANDROID.encode())})
    assert r.json() == {"tipo": "whatsapp", "nombre": "Piso", "mensajes": 3}
    (chat,) = web.get("/v1/jarvis/conexiones").json()["whatsapp"]["chats"]
    assert web.delete(f"/v1/jarvis/conexiones/archivos/{chat['id']}").json() == {"ok": True}
    assert web.delete(f"/v1/jarvis/conexiones/archivos/{chat['id']}").status_code == 404


def test_los_errores_llegan_como_texto(web):
    r = web.put("/v1/jarvis/conexiones/github", json={"clave": "corta"})
    assert r.status_code == 400 and "no parece una clave" in r.json()["detail"]
    r = web.put("/v1/jarvis/conexiones/google", json={"cliente": "x", "secreto": "y"})
    assert r.status_code == 400 and "ID de cliente" in r.json()["detail"]
    assert web.put("/v1/jarvis/conexiones/spotify", json={}).status_code == 422
    assert web.post("/v1/jarvis/conexiones/texto", json={"titulo": "Wifi", "texto": "  "}).status_code == 400
    assert web.post("/v1/jarvis/conexiones/noticias/actualizar").json() == {"ok": False}  # no está conectada


def test_los_sitios_del_tiempo(web, monkeypatch):
    sitio = {"nombre": "Vigo", "zona": "Galicia, España", "lat": 42.233, "lon": -8.723}
    monkeypatch.setattr(meteo, "buscar", lambda q: [sitio] if q == "vigo" else [])
    assert web.get("/v1/jarvis/conexiones/lugares", params={"q": "vigo"}).json() == {"lugares": [sitio]}
    web.desde["dispositivo"] = "movil"
    assert web.put("/v1/jarvis/conexiones/tiempo", json={"lugares": [sitio]}).json() == {"ok": True}
    assert web.get("/v1/jarvis/conexiones").json()["tiempo"] == {"conectada": True, "lugares": [sitio]}
    assert web.put("/v1/jarvis/conexiones/tiempo", json={"lugares": [{**sitio, "lat": 900}]}).status_code == 422
    assert web.put("/v1/jarvis/conexiones/tiempo", json={"lugares": []}).json() == {"ok": True}
    assert not web.get("/v1/jarvis/conexiones").json()["tiempo"]["conectada"]


def test_las_puertas_de_openjarvis_estan_cerradas(web):
    for metodo, ruta in (("POST", "/v1/connectors/spotify/connect"), ("POST", "/v1/connectors/gmail/sync"), ("GET", "/v1/connectors/x/oauth/start"),
                         ("POST", "/v1/connectors/upload/ingest"), ("POST", "/v1/connectors/upload/ingest/files"), ("POST", "/v1/channels/send"),
                         ("POST", "/v1/managed-agents/a/channels"), ("DELETE", "/v1/managed-agents/a/channels/b"),
                         ("POST", "/v1/channels/sendblue/register-webhook"), ("POST", "/webhooks/twilio"), ("GET", "/webhooks/whatsapp")):
        r = web.request(metodo, ruta)
        assert r.status_code == 410 and "Conexiones" in r.json()["detail"], ruta


# ── Google ──


def test_google_se_conecta_desde_la_pagina(casa, caja, monkeypatch):
    abierto = threading.Event()

    def permiso(cliente, secreto, *, abrir=None, parar=None):
        abierto.set()
        while not parar.wait(0.01):
            if "dado" in caja:
                return "llave-de-renovar"
        raise google.ErrorGoogle("Cancelado")

    monkeypatch.setattr(google, "dar_permiso", permiso)
    monkeypatch.setattr(google, "_comprobar", lambda: "yo@ejemplo.test")
    monkeypatch.setattr(google, "anular", lambda llave: True)
    datos = {"cliente": "1-a.apps.googleusercontent.com", "secreto": "inventado"}
    casa.conectar("google", datos)
    assert abierto.wait(5) and casa.ver()["google"] == {"conectada": False, "cuenta": "", "esperando": True, "error": ""}
    casa.quitar("google")  # se arrepiente antes de dar el permiso
    v = quieta(casa)["google"]
    assert not v["esperando"] and not v["conectada"] and v["error"] == ""

    caja["dado"] = "sí"
    casa.conectar("google", datos)
    conectada = {"conectada": True, "cuenta": "yo@ejemplo.test", "esperando": False, "error": ""}
    assert quieta(casa)["google"] == conectada
    del caja["dado"]
    casa.conectar("google", datos)  # con otro cliente, y se arrepiente: la que había sigue
    assert casa.quitar("google") == "" and casa.ver()["google"] == conectada
    assert "inventado" not in json.dumps(casa.ver())
    assert casa.quitar("google") == "Permiso anulado en Google y llave borrada" and not casa.ver()["google"]["conectada"]


def test_google_dice_por_que_no(casa, caja, monkeypatch):
    monkeypatch.setattr(google, "dar_permiso", lambda *a, **k: "llave")
    monkeypatch.setattr(google, "anular", lambda llave: True)

    def no():
        raise google.ErrorGoogle("Falta activar la Gmail API")

    monkeypatch.setattr(google, "_comprobar", no)
    caja[google.CREDENCIAL] = antes = json.dumps({"id": "i", "secreto": "s", "renovar": "la-de-antes", "cuenta": "yo@ejemplo.test"})
    casa.conectar("google", {"cliente": "1-a.apps.googleusercontent.com", "secreto": "inventado"})
    v = quieta(casa)["google"]
    assert "Gmail API" in v["error"] and v["conectada"] and caja[google.CREDENCIAL] == antes  # sigue valiendo la que había
