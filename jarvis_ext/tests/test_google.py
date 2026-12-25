"""Correo y calendario de Google con un Google falso: ningún test sale a Internet ni toca la credencial de verdad."""

from __future__ import annotations

import base64
import datetime as dt
import json
import threading
import urllib.request
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import pytest

from jarvis_ext import google, permisos
from jarvis_ext.config import JarvisConfig
from jarvis_ext.herramientas import google as h

GUARDADA = {"id": "1-a.apps.googleusercontent.com", "secreto": "s", "renovar": "r"}


@pytest.fixture
def caja(monkeypatch):
    """El Administrador de credenciales, en un diccionario."""
    d: dict[str, str] = {google.CREDENCIAL: json.dumps(GUARDADA)}
    monkeypatch.setattr(google.nube, "leer_clave", lambda n: d.get(n))
    monkeypatch.setattr(google.nube, "guardar_clave", lambda c, n: d.__setitem__(n, c))
    monkeypatch.setattr(google.nube, "borrar_clave", lambda n: d.pop(n, None) is not None)
    google._olvidar()
    yield d
    google._olvidar()


@pytest.fixture
def red(monkeypatch, caja):
    """Respuestas por dirección; apunta lo que se pide."""
    r = SimpleNamespace(gets=[], posts=[], paginas={}, llaves=(200, {"access_token": "acceso", "expires_in": 3600}))

    def get(url, params=None, headers=None, timeout=None):
        r.gets.append((url, params or {}, headers))
        valor = r.paginas[url]
        estado, cuerpo = valor.pop(0) if isinstance(valor, list) else (200, valor)
        return httpx.Response(estado, json=cuerpo)

    def post(url, data=None, timeout=None):
        r.posts.append((url, data))
        return httpx.Response(200) if url == google._ANULAR else httpx.Response(r.llaves[0], json=r.llaves[1])

    monkeypatch.setattr(google.httpx, "get", get)
    monkeypatch.setattr(google.httpx, "post", post)
    return r


def b64(texto: str) -> str:
    return base64.urlsafe_b64encode(texto.encode()).decode().rstrip("=")


# ── Permiso ──


def navegador(respuesta):
    """Hace de navegador: contesta a la dirección local lo que diga `respuesta(consulta)`."""
    visto = {}

    def abrir(url: str) -> None:
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        visto.update(q)

        def ir() -> None:
            for vuelta in respuesta(q):
                try:
                    urllib.request.urlopen(f"{q['redirect_uri']}/?{urlencode(vuelta)}", timeout=5).read()
                except OSError:
                    pass

        threading.Thread(target=ir, daemon=True).start()

    return abrir, visto


def test_solo_pide_lectura_y_descarta_respuestas_falsas(red):
    red.llaves = (200, {"access_token": "a", "refresh_token": "nueva", "scope": " ".join(google.PERMISOS)})
    abrir, visto = navegador(lambda q: [{"code": "malo", "state": "inventado"}, {"code": "bueno", "state": q["state"]}])
    assert google.dar_permiso("cliente", "secreto", abrir=abrir) == "nueva"
    assert all(p.endswith(".readonly") for p in visto["scope"].split()) and len(visto["scope"].split()) == 2
    assert visto["redirect_uri"].startswith("http://127.0.0.1:") and visto["code_challenge_method"] == "S256"
    assert red.posts[0][1]["code"] == "bueno" and red.posts[0][1]["code_verifier"]


@pytest.mark.parametrize("dados, texto", [
    (google.PERMISOS[0], "Faltan permisos"),
    (" ".join([*google.PERMISOS, "https://www.googleapis.com/auth/gmail.modify"]), "más permisos"),
])
def test_permisos_distintos_se_anulan(red, dados, texto):
    red.llaves = (200, {"access_token": "a", "refresh_token": "nueva", "scope": dados})
    abrir, _ = navegador(lambda q: [{"code": "c", "state": q["state"]}])
    with pytest.raises(google.ErrorGoogle, match=texto):
        google.dar_permiso("cliente", "secreto", abrir=abrir)
    assert red.posts[-1] == (google._ANULAR, {"token": "nueva"})


def test_decir_que_no(red):
    abrir, _ = navegador(lambda q: [{"error": "access_denied", "state": q["state"]}])
    with pytest.raises(google.ErrorGoogle, match="No has dado permiso"):
        google.dar_permiso("cliente", "secreto", abrir=abrir)


def test_quitar_anula_y_borra(red, caja, capsys):
    google.main(["quitar"])
    assert red.posts == [(google._ANULAR, {"token": "r"})] and not caja
    assert "anulado" in capsys.readouterr().out


# ── Peticiones ──


def test_solo_a_google(red):
    for url in ("https://ejemplo.com/", google.GMAIL + ".ejemplo.com/x", "https://gmail.googleapis.com/upload/x"):
        with pytest.raises(google.ErrorGoogle, match="no permitida"):
            google.pedir(url)
    assert not red.gets and not red.posts


def test_renueva_una_vez_si_la_llave_no_vale(red):
    red.paginas[f"{google.GMAIL}/profile"] = [(401, {}), (200, {"emailAddress": "yo@x"})]
    assert google.pedir(f"{google.GMAIL}/profile") == {"emailAddress": "yo@x"}
    assert len(red.posts) == 2


def test_errores_claros_y_sin_llaves(red, caja):
    red.paginas[f"{google.GMAIL}/profile"] = [(403, {"error": "accessNotConfigured"})]
    with pytest.raises(google.ErrorGoogle, match="Gmail API"):
        google.pedir(f"{google.GMAIL}/profile")
    google._olvidar()
    red.llaves = (400, {"error": "invalid_grant"})
    r = h.BuscarCorreo().execute()
    assert not r.success and "ha caducado" in r.content and "página «Conexiones»" in r.content
    caja.clear()
    r = h.VerCalendario().execute()
    assert not r.success and "no están conectados" in r.content and "buscar_en_lo_mio" not in r.content


def test_si_no_esta_en_google_puede_estar_en_sus_chats(red, caja, monkeypatch):
    monkeypatch.setattr(h, "donde_mirar", lambda: ["documentos", "chats de WhatsApp"])
    red.paginas[f"{google.CALENDARIO}/users/me/calendarList"] = [(200, {"items": []})]
    r = h.VerCalendario().execute()
    assert r.success and "Sin eventos" in r.content and "mira también con buscar_en_lo_mio" in r.content
    google._olvidar()
    caja.clear()
    r = h.VerCalendario().execute()
    assert not r.success and "Antes de contestar, mira con buscar_en_lo_mio" in r.content


# ── Herramientas ──


def test_buscar_correo(red):
    red.paginas[f"{google.GMAIL}/messages"] = {"messages": [{"id": "abcdef0123"}], "nextPageToken": "x"}
    red.paginas[f"{google.GMAIL}/messages/abcdef0123"] = {
        "internalDate": "1766570400000", "labelIds": ["UNREAD"], "snippet": "Tu factura",
        "payload": {"headers": [{"name": "From", "value": "Luz <luz@x>"}, {"name": "Subject", "value": "Factura"}]}}
    r = h.BuscarCorreo().execute(sin_leer="true", maximo=900)
    assert r.success and "id abcdef0123" in r.content and "[sin leer]" in r.content and "Hay más correos" in r.content
    assert red.gets[0][1] == {"q": "in:inbox newer_than:7d is:unread", "maxResults": 25}
    h.BuscarCorreo().execute(consulta="from:luz")
    assert red.gets[2][1]["q"] == "from:luz"


def test_leer_correo_con_adjunto_y_html(red):
    red.paginas[f"{google.GMAIL}/messages/abcdef0123"] = {"internalDate": "1766570400000", "payload": {
        "mimeType": "multipart/mixed", "headers": [{"name": "From", "value": "Ana"}],
        "parts": [{"mimeType": "multipart/alternative", "parts": [
                      {"mimeType": "text/html", "body": {"data": b64("<style>x</style><p>Hola, <b>Rubén</b></p>")}}]},
                  {"mimeType": "application/pdf", "filename": "f.pdf", "body": {"attachmentId": "1"}}]}}
    r = h.LeerCorreo().execute(id="abcdef0123")
    assert r.success and "Hola, Rubén" in r.content and "<b>" not in r.content and "Adjuntos (sin abrir): f.pdf" in r.content


def test_leer_correo_id_raro_no_sale(red):
    assert not h.LeerCorreo().execute(id="../drafts/abc").success
    assert not red.gets


def test_calendario(red):
    hoy = dt.date.today()
    manana, pasado = (hoy + dt.timedelta(days=n) for n in (1, 2))
    cuando = dt.datetime.combine(manana, dt.time(17)).astimezone()
    red.paginas[f"{google.CALENDARIO}/users/me/calendarList"] = {"items": [
        {"id": "yo@x", "primary": True, "summary": "yo@x"}, {"id": "fam#1@g", "selected": True, "summary": "Familia"},
        {"id": "otro", "summary": "Oculto"}]}
    red.paginas[f"{google.CALENDARIO}/calendars/yo%40x/events"] = {"items": [
        {"summary": "Dentista", "location": "Calle Mayor", "start": {"dateTime": cuando.astimezone(dt.UTC).isoformat()},
         "end": {"dateTime": (cuando + dt.timedelta(hours=1)).isoformat()}},
        {"summary": "Anulado", "status": "cancelled", "start": {"date": manana.isoformat()}}]}
    red.paginas[f"{google.CALENDARIO}/calendars/fam%231%40g/events"] = {"items": [
        {"summary": "Cumple de Ana", "start": {"date": manana.isoformat()}, "end": {"date": pasado.isoformat()}}]}
    r = h.VerCalendario().execute(desde="mañana")
    lineas = r.content.splitlines()
    assert r.success and lineas[0].startswith("2 eventos") and "Anulado" not in r.content and "Oculto" not in r.content
    assert "Cumple de Ana" in lineas[1] and lineas[1].count("/") == 2 and "todo el día" in lineas[1]
    assert "17:00–18:00" in lineas[2] and "en Calle Mayor" in lineas[2]
    assert not h.VerCalendario().execute(desde="el jueves que viene").success


def test_un_calendario_que_falla_se_dice(red):
    red.paginas[f"{google.CALENDARIO}/users/me/calendarList"] = {"items": [{"id": "a", "primary": True, "summary": "a"}]}
    red.paginas[f"{google.CALENDARIO}/calendars/a/events"] = [(500, {})]
    r = h.VerCalendario().execute()
    assert "No se ha podido leer" in r.content and "Sin eventos" not in r.content


# ── Permisos de JARVIS ──


@pytest.mark.parametrize("nombre", ["buscar_correo", "leer_correo", "ver_calendario"])
def test_es_privado_y_ajeno(nombre):
    p = permisos.Politica(JarvisConfig())
    assert p.decidir(nombre, {}).veredicto is permisos.Veredicto.PERMITIR
    assert nombre in permisos.PRIVADO and nombre in permisos.CONTENIDO_AJENO
    assert p.decidir("powershell", {"orden": "jarvisx google quitar"}).veredicto is permisos.Veredicto.DENEGAR


def test_la_pagina_de_conexiones_tampoco_pide_escribir(monkeypatch):
    from openjarvis.connectors import oauth

    from jarvis_ext import blindaje

    antes = list(oauth.GOOGLE_ALL_SCOPES)
    try:
        blindaje.instalar([])
        assert oauth.OAUTH_PROVIDERS["google"].scopes == list(google.PERMISOS)
    finally:
        blindaje.desinstalar()
        oauth.GOOGLE_ALL_SCOPES[:] = antes
