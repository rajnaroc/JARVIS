"""De dónde se lee: carpetas, noticias, GitHub, Notion y chats de WhatsApp. Ningún test sale a Internet; GitHub y Notion son falsos."""

from __future__ import annotations

import datetime as dt
import io
import zipfile

import httpx
import pytest
from openjarvis.connectors import news_rss, notion

from jarvis_ext import blindaje
from jarvis_ext.agentes import documentos
from jarvis_ext.conexiones import fuentes, whatsapp
from jarvis_ext.conexiones.fuentes import ErrorConexion

CLAVE = "ghp_ClaveInventadaParaLosTests123456"


class Red:
    """Contesta por método y dirección. Una lista son respuestas seguidas; una función decide según la petición."""

    def __init__(self) -> None:
        self.respuestas: dict[tuple[str, str], object] = {}
        self.pedido: list[tuple[str, str, dict]] = []

    def __call__(self, metodo: str):
        def pedir(url, headers=None, params=None, json=None, timeout=None):
            datos = {**(params or {}), **(json or {})}
            self.pedido.append((metodo, url, datos))
            r = self.respuestas[metodo, url]
            r = r.pop(0) if isinstance(r, list) else r(datos) if callable(r) else r
            estado, cuerpo, cabeceras = r if isinstance(r, tuple) else (200, r, {})
            return httpx.Response(estado, json=cuerpo, headers=cabeceras, request=httpx.Request(metodo, url))
        return pedir


@pytest.fixture
def red(monkeypatch):
    r = Red()
    monkeypatch.setattr(httpx, "get", r("GET"))
    monkeypatch.setattr(httpx, "post", r("POST"))
    return r


# ── Carpetas ──


@pytest.fixture
def notas(tmp_path):
    blindaje.instalar([str(tmp_path)])  # lo que parece secreto, en español también
    yield tmp_path
    blindaje.desinstalar()


def leer(carpetas, guardados=None, vistos=None):
    f = fuentes.Documentos(carpetas, guardados or {}, {} if vistos is None else vistos)
    return f, {d.title: d for d in f.sync()}


def test_lee_lo_que_hay_y_no_entra_donde_no_debe(notas):
    (notas / "casa").mkdir()
    (notas / "casa" / "seguro.md").write_text("Póliza del hogar", encoding="utf-8")
    documentos.guardar(notas, "presupuesto.docx", "# Reforma\n\nCocina: 4.000 €", a_pdf=lambda h: b"", mios=[])
    for ruta in ("node_modules/x.md", ".git/y.md", ".oculto.md", "~$presupuesto.docx", "contraseñas.txt", "claves wifi.txt", "foto.png", "a.py"):
        (notas / ruta).parent.mkdir(exist_ok=True)
        (notas / ruta).write_text("no", encoding="utf-8")
    f, docs = leer([notas])
    assert set(docs) == {"seguro.md", "presupuesto.docx"} and not f.aviso
    assert "Cocina" in docs["presupuesto.docx"].content and docs["seguro.md"].url == str(notas / "casa" / "seguro.md")
    assert docs["seguro.md"].timestamp.tzinfo is not None


def test_no_vuelve_a_leer_lo_que_no_ha_cambiado(notas):
    uno = notas / "uno.md"
    uno.write_text("a", encoding="utf-8")
    vistos: dict[str, float] = {}
    f, docs = leer([notas], vistos=vistos)
    guardados = {d.doc_id: d.timestamp.isoformat() for d in docs.values()}
    assert not leer([notas], vistos=vistos)[1] and not leer([notas], guardados)[1]  # en la misma sesión, y al abrir otra vez
    uno.write_text("b", encoding="utf-8")
    import os
    os.utime(uno, (1_900_000_000, 1_900_000_000))
    assert leer([notas], guardados, vistos)[1]["uno.md"].content == "b"
    uno.unlink()
    f, docs = leer([notas], guardados, vistos)
    assert not docs and f.vigentes == set()  # el servicio borra lo que no esté aquí


def test_un_disco_sin_enchufar_no_es_haberlo_borrado(notas):
    (notas / "uno.md").write_text("a", encoding="utf-8")
    f, docs = leer([notas, notas / "no-esta"])
    assert docs and f.vigentes is None and "no-esta" in f.aviso


def test_lo_que_no_se_puede_leer_no_para_a_los_demas(notas):
    (notas / "roto.docx").write_bytes(b"esto no es un word")
    (notas / "bien.txt").write_text("hola", encoding="utf-8")
    vistos: dict[str, float] = {}
    assert set(leer([notas], vistos=vistos)[1]) == {"bien.txt"} and len(vistos) == 2


def test_si_hay_muchos_los_mas_recientes(notas, monkeypatch):
    import os
    monkeypatch.setattr(fuentes, "MAX_DOCUMENTOS", 2)
    for i in range(4):
        (notas / f"{i}.txt").write_text(str(i), encoding="utf-8")
        os.utime(notas / f"{i}.txt", (1_700_000_000 + i, 1_700_000_000 + i))
    f, docs = leer([notas])
    assert set(docs) == {"2.txt", "3.txt"} and "4 documentos" in f.aviso


# ── Noticias ──

RSS = """<?xml version="1.0"?><rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/" xmlns:atom="http://www.w3.org/2005/Atom"><channel>
<title> El Diario   Inventado </title><atom:link rel="self" href="https://diario.test/rss"/>
<item><title><![CDATA[Sube la luz
 un 3&nbsp;%]]></title><link>https://diario.test/1</link><media:title>foto.jpg</media:title>
<description>&lt;p&gt;El recibo &amp;amp;amp; el &lt;b&gt;gas&lt;/b&gt;&lt;/p&gt;</description><pubDate>Fri, 25 Dec 2026 08:00:00 +0100</pubDate></item>
<item><title>Sin fecha</title><link>https://diario.test/2</link></item><item><title></title><link>https://diario.test/3</link></item>
</channel></rss>"""
ATOM = """<feed xmlns="http://www.w3.org/2005/Atom"><title>Blog</title><entry><title>Hola</title><link rel="replies" href="https://blog.test/c"/>
<link href="https://blog.test/hola"/><summary>Resumen</summary><updated>2026-12-24T10:00:00</updated></entry></feed>"""
RDF = """<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel><title>Antiguo</title></channel><item><title>Uno</title><link>https://rdf.test/1</link><dc:date>2026-12-23T10:00:00+02:00</dc:date></item></rdf:RDF>"""


@pytest.fixture
def webs(monkeypatch):
    paginas: dict[str, object] = {}

    def bajar(url):
        r = paginas.get(url, httpx.ConnectError("no hay nadie"))
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(news_rss, "_fetch_feed", bajar)
    return paginas


def test_lee_cualquier_formato_y_fecha(webs):
    webs.update({"r": RSS, "a": ATOM, "d": RDF})
    f = fuentes.Noticias([{"nombre": n, "url": n} for n in "rad"])
    # Con fecha desde: la segunda vez es la que fallaba siempre.
    docs = {d.title: d for d in f.sync(since=dt.datetime(2026, 12, 25, tzinfo=dt.UTC))}
    assert set(docs) == {"Sube la luz un 3 %", "Sin fecha", "Hola", "Uno"} and not f.aviso
    luz = docs["Sube la luz un 3 %"]
    assert luz.content == "El recibo & el gas" and luz.url == "https://diario.test/1" and luz.author == "r"
    assert luz.timestamp == dt.datetime(2026, 12, 25, 7, tzinfo=dt.UTC) and luz.timestamp.utcoffset() == dt.timedelta(0)
    assert docs["Hola"].url == "https://blog.test/hola" and docs["Uno"].timestamp.hour == 8
    assert luz.doc_id in f.leidos and docs["Sin fecha"].doc_id not in f.leidos  # sin fecha: vale la de cuando se vio


def test_un_medio_caido_no_estropea_los_demas(webs):
    webs["bien"] = RSS
    webs["raro"] = "<html>mantenimiento"
    f = fuentes.Noticias([{"nombre": n, "url": n} for n in ("bien", "raro", "caido")])
    assert len(list(f.sync())) == 2 and f.aviso == "No se ha podido leer raro, caido"
    with pytest.raises(ErrorConexion, match="ningún medio"):
        list(fuentes.Noticias([{"nombre": "caido", "url": "caido"}]).sync())


def test_encuentra_el_canal_de_una_web(webs):
    webs["https://diario.test"] = """<html><head><link rel="stylesheet" href="a.css"><LINK rel="alternate" href='/feeds/todo.xml?a=1&amp;b=2'
        type="application/rss+xml" title="Todo"></head>"""
    webs["https://diario.test/feeds/todo.xml?a=1&b=2"] = RSS
    esta = {"nombre": "El Diario Inventado", "url": "https://diario.test/feeds/todo.xml?a=1&b=2"}
    assert fuentes.medio(" diario.test ") == esta == fuentes.medio(esta["url"])
    webs["https://sin.test"] = "<html><head></head>"
    with pytest.raises(ErrorConexion, match="No encuentro el canal"):
        fuentes.medio("sin.test")
    webs["https://sin.test/rss.xml"] = RSS.replace("El Diario   Inventado", "Portada")  # no lo dice, pero está donde siempre
    assert fuentes.medio("sin.test") == {"nombre": "sin.test", "url": "https://sin.test/rss.xml"}
    webs["https://sin.test/rss.xml"] = RSS.replace("Inventado", "- Noticias de última hora")
    assert fuentes.medio("sin.test")["nombre"] == "El Diario"
    assert fuentes.medio("www.xataka.com")["url"] == fuentes.MEDIOS["Xataka"]  # de estos ya se sabe
    with pytest.raises(ErrorConexion, match="No se ha podido abrir"):
        fuentes.medio("caida.test")


@pytest.mark.parametrize("url", ["http://127.0.0.1:11434/", "http://192.168.1.1/rss", "file:///c:/x", "http://[::1]/", "http://usuario:clave@ejemplo.com/"])
def test_solo_webs_publicas(url):
    with pytest.raises(ErrorConexion, match="no es de una web pública"):
        fuentes.medio(url)


# ── GitHub ──


def aviso(id_, tipo="Issue", url: str | None = "https://api.github.com/repos/yo/web/issues/7", motivo="mention", titulo="No carga"):
    return {"id": id_, "reason": motivo, "updated_at": "2026-12-24T09:00:00Z", "subject": {"title": titulo, "type": tipo, "url": url},
            "repository": {"full_name": "yo/web", "html_url": "https://github.com/yo/web"}}


def test_los_avisos_se_entienden_y_se_abren_en_el_navegador(red):
    red.respuestas["GET", "https://api.github.com/notifications"] = (200, [
        aviso("1"), aviso("2", "PullRequest", "https://api.github.com/repos/yo/web/pulls/8", "review_requested"),
        aviso("3", "Release", "https://api.github.com/repos/yo/web/releases/99", "subscribed"), aviso("4", "Discussion", None, "raro")], {})
    f = fuentes.GitHub(CLAVE)
    a, b, c, d = f.sync(since=dt.datetime(2026, 12, 25, tzinfo=dt.UTC))
    assert red.pedido[0][2] == {"per_page": "50"}  # sin fecha: los que falten es que ya están leídos
    assert a.content == "Incidencia en yo/web: te mencionan" and a.url == "https://github.com/yo/web/issues/7"
    assert "piden que lo revises" in b.content and b.url.endswith("/pull/8") and c.url.endswith("/web/releases")
    assert d.content == "Debate en yo/web: raro" and d.url == "https://github.com/yo/web"
    assert f.vigentes == {"github:1", "github:2", "github:3", "github:4"}


@pytest.mark.parametrize("estado, texto", [(401, "ya no acepta la clave"), (403, "permiso «notifications»"), (429, "más despacio"), (500, "error 500")])
def test_los_fallos_se_explican_sin_la_clave(red, estado, texto):
    red.respuestas["GET", "https://api.github.com/notifications"] = (estado, {}, {})
    with pytest.raises(ErrorConexion, match=texto) as e:
        list(fuentes.GitHub(CLAVE).sync())
    assert CLAVE not in str(e.value) and e.value.__cause__ is None


def test_sin_internet(red, monkeypatch):
    def nadie(*_, **__):
        raise httpx.ConnectTimeout("api.github.com")
    monkeypatch.setattr(httpx, "get", nadie)
    with pytest.raises(ErrorConexion, match="conexión a Internet"):
        list(fuentes.GitHub(CLAVE).sync())
    with pytest.raises(ErrorConexion, match="conexión a Internet"):
        fuentes.entrar_en_github(CLAVE)


def test_solo_vale_una_clave_que_no_pueda_hacer_nada_mas(red):
    yo = "GET", "https://api.github.com/user"
    red.respuestas[yo] = (200, {"login": "inventado"}, {"X-OAuth-Scopes": "notifications"})
    assert fuentes.entrar_en_github(CLAVE) == "inventado"
    red.respuestas[yo] = (200, {"login": "inventado"}, {"X-OAuth-Scopes": "notifications, repo, delete_repo"})
    with pytest.raises(ErrorConexion, match=r"más que leer avisos \(delete_repo, repo\)"):
        fuentes.entrar_en_github(CLAVE)
    red.respuestas[yo] = (200, {"login": "inventado"}, {"X-OAuth-Scopes": ""})
    with pytest.raises(ErrorConexion, match="marca «notifications»"):
        fuentes.entrar_en_github(CLAVE)
    red.respuestas[yo] = (401, {}, {})
    with pytest.raises(ErrorConexion, match="no acepta esa clave"):
        fuentes.entrar_en_github(CLAVE)
    with pytest.raises(ErrorConexion, match="ghp_"):
        fuentes.entrar_en_github("github_pat_inventada")


# ── Notion ──

N = notion._NOTION_API_BASE


def texto(tipo, t, **mas):
    return {"id": t, "type": tipo, tipo: {"rich_text": [{"plain_text": t}]}, **mas}


def pagina(id_, titulo="", **mas):
    return {"object": "page", "id": id_, "last_edited_time": "2026-12-25T07:00:00.000Z", "url": f"https://notion.so/{id_}",
            "properties": {"title": {"type": "title", "title": [{"plain_text": titulo}] if titulo else []}}, **mas}


def test_notion_lee_la_pagina_entera_y_espera_si_se_lo_piden(red, monkeypatch):
    esperas = []
    monkeypatch.setattr(fuentes.time, "sleep", esperas.append)
    red.respuestas["POST", f"{N}/search"] = lambda d: {"results": [pagina("p1", "Viaje"), pagina("p2"), pagina("p3", "Tirada", in_trash=True)], "has_more": False}
    red.respuestas["GET", f"{N}/blocks/p1/children"] = [
        (429, {}, {"Retry-After": "3"}),
        {"results": [texto("paragraph", "Uno"), {"id": "cols", "type": "column_list", "column_list": {}, "has_children": True}], "has_more": True, "next_cursor": "c2"},
        {"results": [texto("heading_2", "Dos"), texto("child_page", "x", has_children=True)], "has_more": False}]
    red.respuestas["GET", f"{N}/blocks/cols/children"] = {"results": [
        {"id": "tabla", "type": "table", "table": {}, "has_children": True}, texto("to_do", "Reservar hotel")]}
    red.respuestas["GET", f"{N}/blocks/tabla/children"] = {"results": [
        {"id": "f", "type": "table_row", "table_row": {"cells": [[{"plain_text": "Tren"}], [{"plain_text": "45 €"}]]}}]}
    red.respuestas["GET", f"{N}/blocks/p2/children"] = red.respuestas["GET", f"{N}/blocks/p3/children"] = {"results": []}
    f = fuentes.Notion("ntn_inventada_para_los_tests")
    uno, dos = f.sync()
    assert [uno.content.index(t) for t in ("Uno", "Tren | 45 €", "Reservar hotel", "Dos")] == sorted(uno.content.index(t) for t in ("Uno", "Tren | 45 €", "Reservar hotel", "Dos"))
    assert esperas == [3.0] and uno.title == "Viaje" and uno.url == "https://notion.so/p1"
    assert dos.title == dos.content == "(sin título)" and f.vigentes == {"notion:p1", "notion:p2"}


def test_notion_no_vuelve_a_pedir_lo_que_no_ha_cambiado(red):
    red.respuestas["POST", f"{N}/search"] = lambda d: {"results": [pagina("p1", "Viaje")], "has_more": False}
    red.respuestas["GET", f"{N}/blocks/p1/children"] = {"results": [texto("paragraph", "Uno")]}
    f = fuentes.Notion("ntn_inventada_para_los_tests")
    assert not list(f.sync(since=dt.datetime(2026, 12, 25, 8, tzinfo=dt.UTC))) and f.vigentes == {"notion:p1"}
    # Notion solo dice el minuto: justo después de leerla todavía puede haber cambiado.
    assert list(f.sync(since=dt.datetime(2026, 12, 25, 7, 1, tzinfo=dt.UTC)))


def test_notion_sin_ninguna_pagina_lo_dice(red):
    red.respuestas["POST", f"{N}/search"] = {"results": [], "has_more": False}
    f = fuentes.Notion("ntn_inventada_para_los_tests")
    assert not list(f.sync()) and "no le has dado acceso" in f.aviso
    red.respuestas["GET", f"{N}/users/me"] = {"object": "user", "name": "JARVIS", "bot": {"workspace_name": "Casa"}}
    assert fuentes.entrar_en_notion("ntn_inventada_para_los_tests") == "Casa"


# ── WhatsApp ──

ANDROID = """25/12/26, 7:55 - Los mensajes y las llamadas están cifrados de extremo a extremo.
25/12/26, 7:55 - Lucía Prado: ¿Te viene bien el sábado?
Y si no, el domingo: tú dirás
25/12/26, 7:56 - Marcos: <Multimedia omitido>
25/12/26, 7:57 - Marcos: El sábado a las 21:00
26/12/26, 0:05 - Lucía Prado: Se eliminó este mensaje.
26/12/26, 0:06 - Lucía Prado: Hecho: mesa para 4"""


def uno(texto):
    return [(m.cuando.isoformat(" ", "minutes"), m.quien, m.texto) for m in whatsapp.leer(texto)]


def test_el_chat_de_un_android_en_espanol():
    assert uno(ANDROID) == [
        ("2026-12-25 07:55", "Lucía Prado", "¿Te viene bien el sábado?\nY si no, el domingo: tú dirás"),
        ("2026-12-25 07:57", "Marcos", "El sábado a las 21:00"),
        ("2026-12-26 00:06", "Lucía Prado", "Hecho: mesa para 4")]


@pytest.mark.parametrize("linea, cuando", [
    ("[25/12/26, 7:55:12] Lucía: Hola", "2026-12-25 07:55"),  # iPhone
    ("\u200e[25/12/2026, 19:55:12] Lucía: Hola", "2026-12-25 19:55"),
    ("12/25/26, 7:55\u202fPM - Lucía: Hola", "2026-12-25 19:55"),  # Estados Unidos
    ("25/12/26 7:55 p.\xa0m. - Lucía: Hola", "2026-12-25 19:55"),  # América Latina
    ("25/12/26, 12:05 a. m. - Lucía: Hola", "2026-12-25 00:05"),
    ("25.12.26, 07:55 - Lucía: Hola", "2026-12-25 07:55"),  # Alemania
    ("2026-12-25, 7:55 a.m. - Lucía: Hola", "2026-12-25 07:55"),
])
def test_cada_movil_escribe_la_fecha_a_su_manera(linea, cuando):
    assert uno(linea) == [(cuando, "Lucía", "Hola")]


def test_si_no_esta_claro_cual_es_el_mes_manda_el_orden():
    assert [c for c, *_ in uno("1/2/26, 9:00 - A: x\n1/3/26, 9:00 - A: x\n2/1/26, 9:00 - A: x")] == ["2026-01-02 09:00", "2026-01-03 09:00", "2026-02-01 09:00"]
    assert uno("1/2/26, 9:00 - A: x")[0][0] == "2026-02-01 09:00"  # con uno solo, como aquí


def test_lo_que_no_es_un_chat():
    assert not whatsapp.leer("Lista de la compra\n- pan\n10:30 llamar al banco") and not whatsapp.leer("")
    assert whatsapp.abrir("foto.png", b"x") is None and whatsapp.abrir("roto.zip", b"x") is None


def comprimir(**archivos):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for nombre, datos in archivos.items():
            z.writestr(nombre, datos)
    return b.getvalue()


def test_el_nombre_del_chat():
    def nombre(archivo, datos=ANDROID.encode()):
        abierto = whatsapp.abrir(archivo, datos)
        return whatsapp.nombre_de(abierto[0], whatsapp.leer(abierto[1]))
    assert nombre("Chat de WhatsApp con Lucía Prado.txt") == nombre("Chat de WhatsApp con Lucía Prado (1).txt") == "Lucía Prado"
    assert nombre("WhatsApp Chat with Lucía Prado.txt") == "Lucía Prado"
    assert nombre("Chat de WhatsApp con Piso.zip", comprimir(**{"IMG-1.jpg": b"x", "Chat de WhatsApp con Piso.txt": ANDROID})) == "Piso"
    assert nombre("WhatsApp Chat - Piso.zip", comprimir(**{"_chat.txt": ANDROID})) == "Piso"  # iPhone
    assert nombre("_chat.txt") == "Lucía Prado y Marcos"


def test_un_documento_por_dia():
    a, b = whatsapp.documentos("Piso", whatsapp.leer(ANDROID))
    assert a.content.startswith("07:55 Lucía Prado: ¿Te viene bien") and "07:57 Marcos: El sábado" in a.content and a.participants == ["Lucía Prado", "Marcos"]
    assert a.doc_id.endswith(":2026-12-25") and a.doc_id.rsplit(":", 1)[0] == b.doc_id.rsplit(":", 1)[0] and a.title == "Piso"
